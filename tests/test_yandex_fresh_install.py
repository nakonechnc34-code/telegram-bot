"""Disposable PostgreSQL 17 only; prove production-shaped operator and rollback."""
import os
import secrets
from pathlib import Path
from types import SimpleNamespace
import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
from psycopg2.extras import RealDictCursor
import pytest
from utils import yandex_db as scope

ROOT=Path(__file__).resolve().parents[1]
SQL=ROOT/"docs/sql/wokker-yandex-fresh-install.sql"
NAMES=("wokker-vendor-reviews.sql","wokker-review-daily-digest.sql","wokker-yandex-ratings.sql","wokker-yandex-collector.sql","wokker-yandex-alert-worker.sql","wokker-yandex-source-health.sql","wokker-vendor-all-service-digest.sql","wokker-yandex-dedicated.sql")
ROLES=("wokker_yandex_runtime","wokker_yandex_storage","wokker_yandex_verifier")
SCHEMAS=("wokker_vendor_reviews","wokker_yandex_ratings","wokker_yandex_collector","wokker_yandex_health","wokker_yandex_acl")
DSN=os.getenv("YANDEX_PROVISION_TEST_DSN")

def test_bundle_exact_component_bytes_and_single_transaction():
    bundle=SQL.read_text()
    assert [line for line in bundle.splitlines() if line.strip() in ("BEGIN;","COMMIT;")]==["BEGIN;","COMMIT;"]
    for name in NAMES:
        exact=(ROOT/"docs/sql"/name).read_text()
        body="\n".join(line for line in exact.split("\n") if line.strip() not in ("BEGIN;","COMMIT;")).rstrip()
        assert bundle.split(f"-- BEGIN COMPONENT {name}\n",1)[1].split(f"\n-- END COMPONENT {name}",1)[0]==body
    assert "PASSWORD NULL" in bundle and "PASSWORD '" not in bundle

@pytest.mark.skipif(not DSN,reason="dedicated loopback PG17 only")
def test_pg17_non_super_operator_atomic_install_and_role_drift(monkeypatch,tmp_path):
    parsed=parse_dsn(DSN)
    assert parsed.get("host")=="127.0.0.1" and parsed.get("dbname")=="postgres" and parsed.get("user")=="scope_bootstrap"
    admin=psycopg2.connect(DSN)
    assert 170000<=admin.server_version<180000
    admin.autocommit=True
    operator_secret=secrets.token_urlsafe(24)
    runtime_secret=secrets.token_urlsafe(24)
    operator=None
    def connect_as(user,password):
        return psycopg2.connect(host="127.0.0.1",port=5432,dbname="postgres",user=user,password=password,connect_timeout=3)
    def clean():
        with admin.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM pg_roles WHERE rolname=ANY(%s)",(list(ROLES),))
            assert cur.fetchone()==(0,)
            cur.execute("SELECT COUNT(*) FROM pg_namespace WHERE nspname=ANY(%s)",(list(SCHEMAS),))
            assert cur.fetchone()==(0,)
            cur.execute("SELECT user_id,password_hash FROM public.users")
            assert cur.fetchall()==[(11,"synthetic")]
    try:
        with admin.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE postgres LOGIN CREATEROLE BYPASSRLS PASSWORD {}").format(sql.Literal(operator_secret)))
            cur.execute("CREATE ROLE unrelated_role NOLOGIN")
            cur.execute("ALTER DATABASE postgres OWNER TO postgres")
            cur.execute("ALTER SCHEMA public OWNER TO postgres")
            cur.execute("CREATE SCHEMA extensions")
            cur.execute("REVOKE ALL ON SCHEMA extensions FROM PUBLIC")
            cur.execute("CREATE EXTENSION pg_stat_statements WITH SCHEMA extensions")
            cur.execute("GRANT SELECT ON extensions.pg_stat_statements,extensions.pg_stat_statements_info TO PUBLIC")
        operator=connect_as("postgres",operator_secret)
        operator.autocommit=True
        with operator.cursor() as cur:
            cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text,full_name text,password_hash text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES(11,true,false,'Админ','Synthetic owner','synthetic');
            INSERT INTO public.web_sessions VALUES('synthetic-session',11,NOW());
            INSERT INTO public.restaurants VALUES('a','Point A','open',NULL);""")
        bundle=SQL.read_text()
        # Wrong operator fails before any role/schema changes.
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(bundle)
            cur.execute("ROLLBACK")
        clean()
        # Force failure after all grants/schema/attestation, before commit.
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(bundle.rsplit("COMMIT;",1)[0]+"SELECT 1/0;\nCOMMIT;")
            cur.execute("ROLLBACK")
        clean()
        # Existing PUBLIC grant is detected, not repaired or broadened.
        with operator.cursor() as cur:
            cur.execute("GRANT SELECT ON public.users TO PUBLIC")
            with pytest.raises(psycopg2.Error,match="dedicated privileges not verified"):
                cur.execute(bundle)
            cur.execute("ROLLBACK")
            cur.execute("REVOKE SELECT ON public.users FROM PUBLIC")
        clean()
        # A detached lookalike is not extension-owned, even in a hidden schema.
        with admin.cursor() as cur:
            cur.execute("ALTER EXTENSION pg_stat_statements DROP VIEW extensions.pg_stat_statements")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="dedicated privileges not verified"):
                cur.execute(bundle)
            cur.execute("ROLLBACK")
        clean()
        with admin.cursor() as cur:
            cur.execute("ALTER EXTENSION pg_stat_statements ADD VIEW extensions.pg_stat_statements")
        # A different inaccessible PUBLIC view must also remain a blocker.
        with admin.cursor() as cur:
            cur.execute("CREATE VIEW extensions.unrelated_view AS SELECT 1 AS synthetic")
            cur.execute("GRANT SELECT ON extensions.unrelated_view TO PUBLIC")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="dedicated privileges not verified"):
                cur.execute(bundle)
            cur.execute("ROLLBACK")
        clean()
        with admin.cursor() as cur:
            cur.execute("DROP VIEW extensions.unrelated_view")
        # Exact byte-for-byte bundle now succeeds.
        with operator.cursor() as cur:
            cur.execute(bundle)
            with pytest.raises(psycopg2.Error,match="not a fresh installation"):
                cur.execute(bundle)
            cur.execute("ROLLBACK")
        with admin.cursor() as cur:
            cur.execute("SELECT rolname,rolpassword IS NULL FROM pg_authid WHERE rolname=ANY(%s) ORDER BY rolname",(list(ROLES),))
            assert cur.fetchall()==[(name,True) for name in sorted(ROLES)]
            cur.execute("""SELECT r.rolname,a.rolname,m.grantor,m.admin_option,m.set_option,m.inherit_option
            FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid JOIN pg_roles a ON a.oid=m.member
            WHERE r.rolname=ANY(%s) ORDER BY r.rolname""",(list(ROLES),))
            assert cur.fetchall()==[(name,"postgres",10,True,False,False) for name in sorted(ROLES)]
            cur.execute(sql.SQL("ALTER ROLE wokker_yandex_runtime PASSWORD {}").format(sql.Literal(runtime_secret)))
        def attest():
            runtime=connect_as(ROLES[0],runtime_secret)
            try:
                with runtime,runtime.cursor(cursor_factory=RealDictCursor) as cur:
                    scope._attest(cur,SimpleNamespace(role=ROLES[0],dbname="postgres"))
                    cur.execute("SELECT wokker_yandex_acl.owner_session(11,'synthetic-session') AS ok")
                    assert cur.fetchone()["ok"] is True
            finally:
                runtime.close()
        attest()
        # Independently install the order-observation transport on the existing
        # exact scoped schema; its transaction cannot create partial tables.
        migration=(ROOT/"docs/sql/wokker-vendor-observation-transport.sql").read_text()
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_feed'),to_regclass('wokker_vendor_reviews.order_observation_seen')")
            assert cur.fetchone()==(None,None)
        with operator.cursor() as cur:
            cur.execute(migration)
        attest()
        territory_migration=(ROOT/"docs/sql/wokker-vendor-observation-territories.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(territory_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(territory_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_second_binding'),to_regclass('wokker_vendor_reviews.order_observation_route')")
            assert cur.fetchone()==(None,None)
        with operator.cursor() as cur:
            cur.execute(territory_migration)
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_route','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_route','DELETE')")
            assert cur.fetchone()==(False,False)
        health_migration=(ROOT/"docs/sql/wokker-vendor-periodic-health.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(health_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(health_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_health_status'),to_regclass('wokker_vendor_reviews.order_observation_health_incident')")
            assert cur.fetchone()==(None,None)
        with operator.cursor() as cur:
            cur.execute(health_migration)
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_health_incident','chat_id','UPDATE'),has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_health_incident','state','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_health_incident','DELETE')")
            assert cur.fetchone()==(False,True,False)
        intake_migration=(ROOT/"docs/sql/wokker-vendor-periodic-intake.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(intake_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(intake_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_auto_receipt')")
            assert cur.fetchone()==(None,)
        with operator.cursor() as cur:
            cur.execute(intake_migration)
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_auto_receipt','snapshot_sha256','UPDATE'),has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_auto_receipt','state','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_auto_receipt','DELETE')")
            assert cur.fetchone()==(False,True,False)
        alert_migration=(ROOT/"docs/sql/wokker-vendor-order-alert-claims.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(alert_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(alert_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_alert_claim')")
            assert cur.fetchone()==(None,)
        with operator.cursor() as cur:
            cur.execute(alert_migration)
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_claim','SELECT'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_claim','INSERT'),has_any_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_claim','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_claim','DELETE')")
            assert cur.fetchone()==(True,True,False,False)
        recovery_migration=(ROOT/"docs/sql/wokker-vendor-cutover-recovery.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(recovery_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(recovery_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_cutover_recovery'),to_regclass('wokker_vendor_reviews.order_observation_cutover_claim')")
            assert cur.fetchone()==(None,None)
        with operator.cursor() as cur:
            cur.execute(recovery_migration)
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_recovery','manifest_sha256','UPDATE'),has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_recovery','send_started_at','UPDATE'),has_any_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_claim','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_claim','DELETE')")
            assert cur.fetchone()==(False,True,False,False)
        quarantine_migration=(ROOT/"docs/sql/wokker-vendor-cutover-quarantine.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(quarantine_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(quarantine_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_cutover_quarantine')")
            assert cur.fetchone()==(None,)
        with operator.cursor() as cur:
            cur.execute(quarantine_migration)
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_quarantine','SELECT'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_quarantine','INSERT'),has_any_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_quarantine','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_quarantine','DELETE')")
            assert cur.fetchone()==(True,True,False,False)
        gap_migration=(ROOT/"docs/sql/wokker-vendor-current-gap-recovery.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(gap_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(gap_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_attribute WHERE attrelid='wokker_vendor_reviews.order_observation_cutover_recovery'::regclass AND attname='auto_snapshot_sha256' AND NOT attisdropped")
            assert cur.fetchone()==(0,)
        with operator.cursor() as cur:
            cur.execute(gap_migration)
            with pytest.raises(psycopg2.Error,match="unexpected schema"):
                cur.execute(gap_migration)
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_recovery','auto_snapshot_sha256','SELECT'),has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_recovery','auto_snapshot_sha256','INSERT'),has_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_cutover_recovery','auto_snapshot_sha256','UPDATE')")
            assert cur.fetchone()==(True,True,False)
        deferred_migration=(ROOT/"docs/sql/wokker-vendor-deferred-comment.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(deferred_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(deferred_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_deferred_comment')")
            assert cur.fetchone()==(None,)
        with operator.cursor() as cur:
            cur.execute(deferred_migration)
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_deferred_comment','SELECT'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_deferred_comment','INSERT'),has_any_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_deferred_comment','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_deferred_comment','DELETE')")
            assert cur.fetchone()==(True,True,False,False)
        ordinary_migration=(ROOT/"docs/sql/wokker-vendor-ordinary-quarantine.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(ordinary_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(ordinary_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_alert_quarantine')")
            assert cur.fetchone()==(None,)
        with operator.cursor() as cur:
            cur.execute(ordinary_migration)
            with pytest.raises(psycopg2.Error,match="unexpected schema"):
                cur.execute(ordinary_migration)
            cur.execute("ROLLBACK")
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_quarantine','SELECT'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_quarantine','INSERT'),has_any_column_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_quarantine','UPDATE'),has_table_privilege('wokker_yandex_runtime','wokker_vendor_reviews.order_observation_alert_quarantine','DELETE'),relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='wokker_vendor_reviews.order_observation_alert_quarantine'::regclass")
            assert cur.fetchone()==(True,True,False,False,True,True)
        hold_migration=(ROOT/"docs/sql/wokker-vendor-attempt-hold.sql").read_text()
        def storage_membership():
            with admin.cursor() as cur:
                cur.execute("""SELECT grantor,admin_option,inherit_option,set_option FROM pg_auth_members
                    WHERE roleid='wokker_yandex_storage'::regrole AND member='postgres'::regrole ORDER BY grantor""")
                return cur.fetchall()
        original_membership=storage_membership()
        assert original_membership==[(10,True,False,False)]
        # If the operator already has a self-granted membership, never
        # overwrite/revoke it as though it were created by this migration.
        with operator.cursor() as cur:
            cur.execute("GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres")
            with_self=storage_membership()
            assert len(with_self)==2 and original_membership[0] in with_self
            with pytest.raises(psycopg2.Error,match="existing operator storage membership"):cur.execute(hold_migration)
            cur.execute("ROLLBACK")
            assert storage_membership()==with_self
            cur.execute("REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres")
        assert storage_membership()==original_membership
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):cur.execute(hold_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(hold_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0; COMMIT;")
            cur.execute("ROLLBACK")
        assert storage_membership()==original_membership
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_attempt_hold')")
            assert cur.fetchone()==(None,)
        # Supabase-style hostile default ACL must abort, not silently create
        # a table accessible to other Data API roles or broader runtime writes.
        with admin.cursor() as cur:
            for role in ("anon","authenticated","service_role"):
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname=%s",(role,))
                if not cur.fetchone():cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))
            cur.execute("ALTER DEFAULT PRIVILEGES FOR ROLE wokker_yandex_storage IN SCHEMA wokker_vendor_reviews GRANT ALL ON TABLES TO anon,authenticated,service_role,wokker_yandex_runtime")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="unexpected ACL"):cur.execute(hold_migration)
            cur.execute("ROLLBACK")
        with admin.cursor() as cur:
            cur.execute("SELECT to_regclass('wokker_vendor_reviews.order_observation_attempt_hold')")
            assert cur.fetchone()==(None,)
            cur.execute("ALTER DEFAULT PRIVILEGES FOR ROLE wokker_yandex_storage IN SCHEMA wokker_vendor_reviews REVOKE ALL ON TABLES FROM anon,authenticated,service_role,wokker_yandex_runtime")
        attest()
        with operator.cursor() as cur:
            cur.execute(hold_migration)
            with pytest.raises(psycopg2.Error,match="unexpected schema"):cur.execute(hold_migration)
            cur.execute("ROLLBACK")
        assert storage_membership()==original_membership
        attest()
        with admin.cursor() as cur:
            cur.execute("""SELECT has_table_privilege('wokker_yandex_runtime',oid,'SELECT'),
                has_table_privilege('wokker_yandex_runtime',oid,'INSERT'),
                has_any_column_privilege('wokker_yandex_runtime',oid,'UPDATE'),
                has_table_privilege('wokker_yandex_runtime',oid,'DELETE'),relrowsecurity,relforcerowsecurity
                FROM pg_class WHERE oid='wokker_vendor_reviews.order_observation_attempt_hold'::regclass""")
            assert cur.fetchone()==(True,True,False,False,True,True)
            for role in ("anon","authenticated","service_role"):
                cur.execute("SELECT has_table_privilege(%s,'wokker_vendor_reviews.order_observation_attempt_hold','SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')",(role,))
                assert cur.fetchone()==(False,)
            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_attempt_hold")
            assert cur.fetchone()==(0,)
        # Exact old V1 role attestation excludes the new privileged relation:
        # any new connection from that old version must fail closed. Already
        # attested connections retain original-token semantics, covered separately.
        old_attest=scope._ATTEST.replace(
            " UNION ALL SELECT 'wokker_vendor_reviews','order_observation_attempt_hold',true,true,false,false\n WHERE to_regclass('wokker_vendor_reviews.order_observation_attempt_hold') IS NOT NULL\n","")
        assert old_attest!=scope._ATTEST
        with monkeypatch.context() as old:
            old.setattr(scope,"_ATTEST",old_attest)
            with pytest.raises(scope.Unavailable):attest()
        attest()
        correction_migration=(ROOT/"docs/sql/wokker-yandex-rating-corrections.sql").read_text()
        with admin.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="wrong operator"):
                cur.execute(correction_migration)
            cur.execute("ROLLBACK")
        with operator.cursor() as cur:
            with pytest.raises(psycopg2.Error,match="division by zero"):
                cur.execute(correction_migration.rsplit("COMMIT;",1)[0]+"SELECT 1/0;\nCOMMIT;")
            cur.execute("ROLLBACK")
            cur.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='wokker_yandex_ratings' AND c.relname='correction'")
            assert cur.fetchone()==(0,)
            cur.execute(correction_migration)
            with pytest.raises(psycopg2.Error,match="unexpected schema"):
                cur.execute(correction_migration)
            cur.execute("ROLLBACK")
        attest()
        from contextlib import contextmanager
        from datetime import datetime,timedelta,timezone
        from zoneinfo import ZoneInfo
        import hashlib
        from utils import vendor_observation_transport as obs
        from routes import vendor_reviews as reviews
        from uuid import uuid4
        generation,binding,mapping_rev=map(str,(uuid4(),uuid4(),uuid4()))
        token=secrets.token_urlsafe(32)
        header="WokkerVendorObservation "+token
        for key,value in {
            "WOKKER_VENDOR_OBSERVATION_ENABLED":"1","WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED":"1",
            "WOKKER_VENDOR_OBSERVATION_SEND":"1","WOKKER_VENDOR_OBSERVATION_GENERATION":generation,
            "WOKKER_VENDOR_OBSERVATION_BINDING":binding,"WOKKER_VENDOR_OBSERVATION_MAPPING":mapping_rev,
            "WOKKER_VENDOR_OBSERVATION_TOKEN_SHA256":hashlib.sha256(token.encode()).hexdigest(),
            "WOKKER_VENDOR_OBSERVATION_HMAC_KEY":secrets.token_hex(32),
            "WOKKER_VENDOR_REVIEW_ADMIN":"1","WOKKER_VENDOR_REVIEW_OWNER_ID":"11",
            "WOKKER_YANDEX_RATINGS_ADMIN":"1","WOKKER_YANDEX_RATINGS_OWNER_ID":"11",
            "WOKKER_VENDOR_REVIEW_IDS_VERIFIED":"0"
        }.items():monkeypatch.setenv(key,value)
        @contextmanager
        def isolated_connection():
            runtime=connect_as(ROLES[0],runtime_secret)
            try:
                with runtime,runtime.cursor(cursor_factory=RealDictCursor) as cur:
                    scope._attest(cur,SimpleNamespace(role=ROLES[0],dbname="postgres"))
                    yield runtime
            finally:runtime.close()
        monkeypatch.setattr(obs,"get_conn",isolated_connection)
        # Delivery now requires an explicit matching ratings territory.
        with operator.cursor() as cur:
            cur.execute("INSERT INTO public.users VALUES(21,false,false,'ТУ','Synthetic manager','synthetic')")
            cur.execute("UPDATE public.restaurants SET territory_manager_id=21 WHERE key='a'")
        with isolated_connection() as conn,conn.cursor() as cur:
            cur.execute("""INSERT INTO wokker_vendor_reviews.binding
                (revision,owner_id,chat_id,topic_id,topic_link,interval_minutes,test_state,test_receipt,tested_at)
                 VALUES(%s,11,-100123,8,'synthetic',15,'sent',1,NOW())""",(binding,))
            cur.execute("""INSERT INTO wokker_yandex_ratings.settings(owner_id,revision,mapping) VALUES(11,%s,'{"a":{"vendor":"Point A address"}}')""",(mapping_rev,))
            cur.execute("""INSERT INTO wokker_yandex_ratings.binding(schedule_id,revision,owner_id,territory_id,chat_id,topic_id,topic_link,
                daily_time,weekdays,overview_periods,include_overview,test_state)
                VALUES(%s,%s,11,21,-100123,8,'synthetic','15:30',ARRAY[0,1,2,3,4,5,6],'{}',false,'sent')""",(str(uuid4()),str(uuid4())))
        calls=[]
        monkeypatch.setattr(reviews,"api",lambda:object())
        monkeypatch.setattr(reviews,"verify_group",lambda client,chat:None)
        def delivered(client,chat,topic,message):
            assert (chat,topic)==(-100123,8)
            calls.append(message)
            return 987
        monkeypatch.setattr(reviews,"send",delivered)
        now=datetime(2026,12,24,10,tzinfo=timezone.utc)
        day=now.astimezone(ZoneInfo("Europe/Moscow")).date()
        def snapshot(at,ratings):
            return {"source":"vendor","service":"vendor_all","filter":"all","interface":"authorized_visible_ui",
                "window_mode":"rolling_day_ui","complete":True,"pagination_complete":True,"all_ratings":True,
                "all_comments":True,"all_statuses":True,"from_date":(day-timedelta(days=1)).isoformat(),
                "through_date":day.isoformat(),"observed_at":at.isoformat(),"visible_total":len(ratings),
                "point_scope":{"a":"Point A address"},"rows":[{"restaurant_key":"a","source_key":"Point A address",
                "visible_order_number":f"261224-{i:07d}","display_group_day":day.isoformat(),"rating":rate,
                "kind":"restaurant_feedback"} for i,rate in ratings]}
        first=snapshot(now,[(1,5)])
        with pytest.raises(obs.Reject):obs.ingest("wrong",first,now)
        assert obs.ingest(header,first,now)=={"baseline":True,"visible":1,"queued":0}
        assert obs.next_pending(header,now)=={"state":"empty"}
        def dispatch_current(at):
            candidate=obs.next_pending(header,at)
            if candidate["state"]=="empty":return candidate
            payload={k:v for k,v in candidate.items() if k!="state"}
            return obs.dispatch(header,{**payload,"comment":None},at)
        later=now+timedelta(minutes=5)
        second=snapshot(later,[(1,5),(2,2)])
        assert obs.ingest(header,second,later)=={"baseline":False,"visible":2,"queued":1}
        monkeypatch.setenv("WOKKER_VENDOR_OBSERVATION_SEND","0")
        with pytest.raises(obs.Reject):dispatch_current(later)
        monkeypatch.setenv("WOKKER_VENDOR_OBSERVATION_SEND","1")
        assert dispatch_current(later)=={"state":"sent"}
        assert dispatch_current(later)=={"state":"empty"}
        assert len(calls)==1 and "261224-0000002" in calls[0] and "оценка по заказу" in calls[0]
        with pytest.raises(obs.Reject):obs.ingest(header,second,later)
        later+=timedelta(minutes=5)
        assert obs.ingest(header,snapshot(later,[(1,5),(2,2),(3,4)]),later)["queued"]==1
        def uncertain(*args):raise TimeoutError
        monkeypatch.setattr(reviews,"send",uncertain)
        assert dispatch_current(later)=={"state":"unconfirmed"}
        assert dispatch_current(later)=={"state":"empty"}
        with isolated_connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT state,order_number FROM wokker_vendor_reviews.order_observation_seen ORDER BY state")
            assert cur.fetchall()==[("baseline",None),("sent",None),("unconfirmed",None)]
        # Revoking owner or changing pinned configuration must stop both endpoints.
        monkeypatch.setenv("WOKKER_VENDOR_OBSERVATION_MAPPING",str(uuid4()))
        with pytest.raises(obs.Reject):dispatch_current(later)
        monkeypatch.setenv("WOKKER_VENDOR_OBSERVATION_MAPPING",mapping_rev)
        monkeypatch.setenv("WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED","0")
        with pytest.raises(obs.Reject):obs.ingest(header,snapshot(later,[(1,5)]),later)
        # Real restricted login has the dormant view ACL but cannot access schema.
        runtime=connect_as(ROLES[0],runtime_secret)
        try:
            for view in ("pg_stat_statements","pg_stat_statements_info"):
                with runtime,runtime.cursor() as cur:
                    cur.execute("SELECT has_schema_privilege(current_user,'extensions','USAGE')")
                    assert cur.fetchone()==(False,)
                with pytest.raises(psycopg2.errors.InsufficientPrivilege,match="permission denied for schema extensions"),runtime,runtime.cursor() as cur:
                    cur.execute(sql.SQL("SELECT * FROM extensions.{} LIMIT 1").format(sql.Identifier(view)))
        finally:
            runtime.close()
        with admin.cursor() as cur:
            cur.execute("GRANT USAGE ON SCHEMA extensions TO wokker_yandex_runtime")
        with pytest.raises(scope.Unavailable):attest()
        with admin.cursor() as cur:
            cur.execute("REVOKE USAGE ON SCHEMA extensions FROM wokker_yandex_runtime")
            cur.execute("GRANT SELECT ON extensions.pg_stat_statements TO wokker_yandex_runtime WITH GRANT OPTION")
        with pytest.raises(scope.Unavailable):attest()
        with admin.cursor() as cur:
            cur.execute("REVOKE SELECT ON extensions.pg_stat_statements FROM wokker_yandex_runtime")
        attest()
        with admin.cursor() as cur:
            cur.execute("GRANT wokker_yandex_runtime TO unrelated_role WITH ADMIN TRUE,SET FALSE,INHERIT FALSE")
        with pytest.raises(scope.Unavailable):attest()
        with admin.cursor() as cur:
            cur.execute("REVOKE wokker_yandex_runtime FROM unrelated_role")
            cur.execute("GRANT unrelated_role TO wokker_yandex_runtime WITH SET FALSE,INHERIT FALSE")
        with pytest.raises(scope.Unavailable):attest()
        with admin.cursor() as cur:
            cur.execute("REVOKE unrelated_role FROM wokker_yandex_runtime")
            cur.execute("GRANT wokker_yandex_runtime TO postgres WITH SET TRUE")
        with pytest.raises(scope.Unavailable):attest()
        with admin.cursor() as cur:
            cur.execute("GRANT wokker_yandex_runtime TO postgres WITH SET FALSE,INHERIT FALSE,ADMIN TRUE")
        # V2 OFF-compatible independent schema/reader, never grants access
        # to any V1 row. Exercise real portal owner verifier + READ ONLY role.
        from labs import vendor_v2_protocol as v2
        from routes import vendor_exceptions_v2 as v2_routes,portal_session as portal
        from utils import vendor_v2_reader_db as v2_reader
        from aiohttp import web
        from aiohttp.test_utils import TestClient,TestServer
        import asyncio,json
        migration_v2=(ROOT/"docs/sql/wokker-vendor-v2-staged-lab.sql").read_text()
        with operator.cursor() as cur:cur.execute(migration_v2)
        attest() # existing exact V1 role remains compatible
        v2_password=secrets.token_urlsafe(24);v2_reader_password=secrets.token_urlsafe(24)
        with admin.cursor() as cur:
            cur.execute(sql.SQL("ALTER ROLE wokker_vendor_v2_runtime PASSWORD {}").format(sql.Literal(v2_password)))
            cur.execute(sql.SQL("ALTER ROLE wokker_vendor_v2_reader PASSWORD {}").format(sql.Literal(v2_reader_password)))
            cur.execute("SELECT has_schema_privilege('wokker_yandex_runtime','wokker_vendor_v2','USAGE'),has_schema_privilege('wokker_vendor_v2_reader','wokker_vendor_reviews','USAGE')")
            assert cur.fetchone()==(False,False)
            cur.execute("SELECT has_table_privilege('wokker_vendor_v2_reader','wokker_vendor_reviews.order_observation_attempt_hold','SELECT,INSERT,UPDATE,DELETE')")
            assert cur.fetchone()==(False,)
            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_attempt_hold")
            original_hold_count=cur.fetchone()[0]
        wall=datetime.now(timezone.utc);v2_boundary=wall-timedelta(minutes=1)
        v2_generation=str(uuid4());route_revision=str(uuid4())
        v2_target=[{"route_key":"example","revision":route_revision,"chat_id":-100555,"topic_id":9}]
        v2_scope=v2.digest(["synthetic-scope"]);v2_route_sha=v2.digest(v2_target)
        seal_key=b"s"*32;selector_key=b"r"*32;source_key=b"p"*32
        seal={"owner_id":11,"generation":v2_generation,"scope_sha":v2_scope,"route_sha":v2_route_sha,
              "boundary":v2_boundary.isoformat(),"old_receipt_commitment":v2.digest(["fixture-only"]),
              "occupied":[],"blocked_routes":[]}
        seal_signature=v2.signed(seal_key,"vendor-v2-legacy-seal",seal)
        with operator.cursor() as cur:
            cur.execute("BEGIN; GRANT wokker_vendor_v2_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres; SET LOCAL ROLE wokker_vendor_v2_storage")
            cur.execute("INSERT INTO wokker_vendor_v2.control VALUES(true,%s,%s,%s,%s,%s,%s,%s)",(11,v2_generation,v2_scope,v2_route_sha,v2.digest(seal),v2_boundary,wall+timedelta(hours=1)))
            cur.execute("INSERT INTO wokker_vendor_v2.route VALUES(%(route_key)s,%(revision)s,%(chat_id)s,%(topic_id)s)",v2_target[0])
            cur.execute("RESET ROLE; REVOKE wokker_vendor_v2_storage FROM postgres GRANTED BY postgres; COMMIT;")
        # No source authority seed or actual source; isolated V2 lab packet only.
        staged={"version":2,"owner_id":11,"generation":v2_generation,"scope_sha":v2_scope,"route_sha":v2_route_sha,
            "observed_at":wall.isoformat(),"expires_at":(wall+timedelta(minutes=5)).isoformat(),"complete":True,
            "rows":[{"review_hash":v2.digest(["synthetic-order"]),"route_key":"example","revision":route_revision,
              "rating":5,"display_day":wall.astimezone(ZoneInfo("Europe/Moscow")).date().isoformat(),
              "first_seen":(wall-timedelta(seconds=10)).isoformat(),"proof_sha":v2.digest(["fixture-proof"]),"proof_state":"absent","checked_at":wall.isoformat()}]}
        writer=connect_as("wokker_vendor_v2_runtime",v2_password)
        try:
            assert v2.ingest(writer,staged,v2.signed(source_key,"vendor-v2-source-packet",staged),source_key,seal,seal_signature,seal_key,wall)[0]=="ACK_STORAGE_V2"
        finally:writer.close()
        read_user=connect_as("wokker_vendor_v2_reader",v2_reader_password)
        try:
            with pytest.raises(psycopg2.Error),read_user,read_user.cursor() as cur:
                cur.execute("INSERT INTO wokker_vendor_v2.claim(review_hash) VALUES(%s)",(v2.digest(["denied"]),))
            with pytest.raises(psycopg2.Error),read_user,read_user.cursor() as cur:
                cur.execute("SELECT * FROM wokker_vendor_reviews.order_observation_seen")
        finally:read_user.close()
        # Real portal cookie HMAC and actual V1 owner_session SQL.
        portal_secret="17"*32
        good_cookie="A"*43;bad_cookie="B"*43;mobile_cookie="m."+"C"*43
        monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET",portal_secret)
        with operator.cursor() as cur:
            for cookie,uid in ((good_cookie,11),(bad_cookie,21),(mobile_cookie,11)):
                cur.execute("INSERT INTO public.web_sessions(token,user_id,last_used_at) VALUES(%s,%s,NOW())",
                    (portal._session_db_key(cookie,bytes.fromhex(portal_secret)),uid))
        monkeypatch.setattr(reviews,"get_conn",isolated_connection) # actual verifier/guard SQL
        seal_file=tmp_path/"v2-seal.json";seal_file.write_text(json.dumps({"seal":seal,"signature":seal_signature}));seal_file.chmod(0o600)
        for k,value in {v2_reader.FLAG:"0",v2_reader.DB_FLAG:"1",v2_reader.ROLE_KEY:v2_reader.ROLE,
                v2_reader.URL_KEY:"postgresql://wokker_vendor_v2_reader:synthetic@db.abcdefghijklmnopqrst.supabase.co:5432/postgres?sslmode=verify-full",
                v2_reader.MODE_KEY:"direct",v2_reader.CA_KEY:str(tmp_path/"synthetic-ca.pem"),
                v2_reader.SEAL_FILE:str(seal_file),v2_reader.SEAL_KEY:seal_key.hex(),v2_reader.SELECTOR_KEY:selector_key.hex()}.items():
            monkeypatch.setenv(k,value)
        real_connection=v2_reader.connection;opens=[]
        @contextmanager
        def local_primary():
            db=connect_as("postgres",operator_secret)
            try:
                with db:yield db
            finally:db.close()
        def opener(**kwargs):
            assert kwargs["sslmode"]=="verify-full" and kwargs["user"]==v2_reader.ROLE and kwargs["host"]=="db.abcdefghijklmnopqrst.supabase.co"
            assert kwargs["sslrootcert"]==str(tmp_path/"synthetic-ca.pem")
            opens.append(1)
            return connect_as(v2_reader.ROLE,v2_reader_password)
        monkeypatch.setattr(v2_reader,"connection",lambda:real_connection(opener=opener,primary_factory=local_primary))
        headers={"Host":portal.PORTAL_HOST,"Origin":portal.PORTAL_ORIGIN,"Sec-Fetch-Site":"same-origin",
                 "Cookie":portal.PORTAL_COOKIE_NAME+"="+good_cookie}
        body={"route":None,"state":None,"limit":100}
        async def route_scenario():
            disabled=web.Application();v2_routes.mount(disabled)
            async with TestClient(TestServer(disabled)) as client:
                assert (await client.post(v2_routes.API,json=body,headers=headers)).status==404
                assert (await client.get(v2_routes.PAGE,headers=headers)).status==404
            assert not opens
            monkeypatch.setenv(v2_reader.FLAG,"1")
            mounted=web.Application();v2_routes.mount(mounted)
            async with TestClient(TestServer(mounted)) as client:
                for h in (dict(headers,Origin="https://other.invalid"),dict(headers,Cookie=portal.PORTAL_COOKIE_NAME+"="+bad_cookie),
                          dict(headers,Cookie=portal.PORTAL_COOKIE_NAME+"="+mobile_cookie)):
                    assert (await client.post(v2_routes.API,json=body,headers=h)).status==403
                assert not opens
                assert (await client.post(v2_routes.API,json={**body,"owner":11},headers=headers)).status==400
                page=await client.get(v2_routes.PAGE,headers=headers)
                assert page.status==200 and "Требуют внимания" in await page.text()
                assert (await client.get(v2_routes.PAGE+".js",headers=headers)).status==200
                data=await client.post(v2_routes.API,json=body,headers=headers)
                assert data.status==200,await data.text()
                payload=await data.json()
                assert payload["total"]==1 and payload["rows"][0]["state"]=="pending_unclaimed"
                assert not payload["manual_claim_allowed"] and not payload["short_order_available"]
                assert payload["rows"][0]["restaurant_key"] is None
                assert (await client.post(v2_routes.API+"/send",json=body,headers=headers)).status==404
                with admin.cursor() as cur:
                    cur.execute("GRANT INSERT ON wokker_vendor_v2.claim TO wokker_vendor_v2_reader")
                try:assert (await client.post(v2_routes.API,json=body,headers=headers)).status==503
                finally:
                    with admin.cursor() as cur:cur.execute("REVOKE INSERT ON wokker_vendor_v2.claim FROM wokker_vendor_v2_reader")
                assert (await client.post(v2_routes.API,json=body,headers=headers)).status==200
                monkeypatch.setenv(v2_reader.FLAG,"0")
                assert (await client.post(v2_routes.API,json=body,headers=headers)).status==404
                assert (await client.get(v2_routes.PAGE,headers=headers)).status==404
        asyncio.run(route_scenario())
        attest()
        with admin.cursor() as cur:
            cur.execute("SELECT state,order_number FROM wokker_vendor_reviews.order_observation_seen ORDER BY state")
            assert cur.fetchall()==[("baseline",None),("sent",None),("unconfirmed",None)]
            cur.execute("SELECT count(*) FROM wokker_vendor_v2.claim")
            assert cur.fetchone()==(0,)
            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_attempt_hold")
            assert cur.fetchone()==(original_hold_count,)
        attest()
    finally:
        if operator is not None:operator.close()
        admin.close()
