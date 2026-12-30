import os
import secrets
from contextlib import contextmanager
from pathlib import Path
import psycopg2
from psycopg2 import sql
from psycopg2.extensions import parse_dsn
import pytest
from utils import yandex_db as scope

DSN=os.getenv("YANDEX_DEDICATED_TEST_DSN")
ROOT=Path(__file__).resolve().parents[1]
ROLES=("wokker_yandex_runtime","wokker_yandex_storage","wokker_yandex_verifier")

def test_off_and_invalid_config_never_open():
    def forbidden(*args,**kwargs):
        pytest.fail("disabled connection touched DB")
    for env in ({}, {"WOKKER_YANDEX_SCOPED_DB_ENABLED":"1"}, {scope.ROLE_KEY:"postgres", "WOKKER_YANDEX_SCOPED_DB_ENABLED":"1"}):
        with pytest.raises(scope.Unavailable), scope.get_conn(environ=env,opener=forbidden,primary_factory=forbidden):
            pass

@pytest.mark.skipif(not DSN,reason="dedicated loopback PostgreSQL only")
def test_real_roles_guards_witness_and_drift():
    parsed=parse_dsn(DSN)
    assert parsed.get("host")=="127.0.0.1" and parsed.get("dbname")=="yandex_scope_test"
    admin=psycopg2.connect(DSN)
    password=secrets.token_urlsafe(32)
    try:
        with admin, admin.cursor() as cur:
            for role in ROLES:
                cur.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION").format(sql.Identifier(role)))
            cur.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(ROLES[0]),sql.Literal(password)))
            cur.execute("""CREATE TABLE public.users(user_id bigint PRIMARY KEY,is_super_admin boolean,is_fired boolean,position text,full_name text,password_hash text);
            CREATE TABLE public.web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
            CREATE TABLE public.control_guest_identity_history(user_id bigint);
            CREATE TABLE public.restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
            CREATE TABLE public.sales_telegram_schedules(chat_id bigint,topic_id integer);
            CREATE TABLE public.telegram_group_reminders(chat_id bigint,topic_id integer);
            INSERT INTO public.users VALUES (11,true,false,'Админ','Synthetic owner','fake'),(21,false,false,'ТУ','Synthetic manager','fake'),(22,true,false,'Тайный гость','Synthetic guest','fake');
            INSERT INTO public.web_sessions VALUES ('owner-session',11,NOW()),('stale',11,NOW()-interval '31 days'),('guest',22,NOW());
            INSERT INTO public.restaurants VALUES ('a','Point A','open',21),('closed','Closed','closed',21),('office','Office','open',21);
            INSERT INTO public.sales_telegram_schedules VALUES(-100,8);""")
            for filename in ("wokker-vendor-reviews.sql","wokker-review-daily-digest.sql","wokker-yandex-ratings.sql","wokker-yandex-collector.sql","wokker-yandex-alert-worker.sql","wokker-yandex-source-health.sql","wokker-vendor-all-service-digest.sql","wokker-yandex-dedicated.sql"):
                cur.execute((ROOT/"docs/sql"/filename).read_text())
        env={"WOKKER_YANDEX_SCOPED_DB_ENABLED":"1",scope.ROLE_KEY:ROLES[0],scope.MODE_KEY:"direct",scope.CA_KEY:"/synthetic-ca",scope.URL_KEY:f"postgresql://{ROLES[0]}:{password}@db.aaaaaaaaaaaaaaaaaaaa.supabase.co:5432/yandex_scope_test?sslmode=verify-full"}
        @contextmanager
        def primary():
            with psycopg2.connect(DSN) as conn:
                try:yield conn
                finally:pass
            conn.close()
        def opener(**kwargs):
            assert kwargs["sslmode"]=="verify-full" and kwargs["user"]==ROLES[0] and kwargs["host"]=="db.aaaaaaaaaaaaaaaaaaaa.supabase.co"
            return psycopg2.connect(host="127.0.0.1",port=5432,dbname="yandex_scope_test",user=ROLES[0],password=password,connect_timeout=3)
        def connection():
            return scope.get_conn(environ=env,opener=opener,primary_factory=primary)
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT wokker_yandex_acl.owner_session(11,'owner-session'),wokker_yandex_acl.owner_session(11,'stale'),wokker_yandex_acl.owner_active(22),wokker_yandex_acl.topic_conflict(-100,8)")
            assert cur.fetchone()==(True,False,False,True)
            cur.execute("SELECT key FROM wokker_yandex_acl.active_points(NULL,NULL)")
            assert cur.fetchall()==[("a",)]
            cur.execute("SELECT user_id FROM wokker_yandex_acl.territories()")
            assert cur.fetchall()==[(21,)]
            cur.execute("INSERT INTO wokker_vendor_reviews.source_proof_gate(source,observed_at) VALUES('vendor',NOW())")
        # Standalone status/control is optional and operator-provisioned. The
        # exact scoped role may update heartbeat only, never mode/owner/epoch.
        with admin,admin.cursor() as cur:
            cur.execute("""CREATE TABLE wokker_vendor_reviews.worker_control(
                singleton boolean PRIMARY KEY CHECK(singleton),contract_version integer NOT NULL CHECK(contract_version=1),
                owner_id bigint NOT NULL,mode text NOT NULL CHECK(mode IN('off','inline','external')),
                epoch uuid NOT NULL,last_result text,last_attempt timestamptz);
                INSERT INTO wokker_vendor_reviews.worker_control VALUES(true,1,11,'off','00000000-0000-4000-8000-000000000001',NULL,NULL);
                ALTER TABLE wokker_vendor_reviews.worker_control OWNER TO wokker_yandex_storage;
                ALTER TABLE wokker_vendor_reviews.worker_control ENABLE ROW LEVEL SECURITY;
                ALTER TABLE wokker_vendor_reviews.worker_control FORCE ROW LEVEL SECURITY;
                CREATE POLICY scoped_runtime ON wokker_vendor_reviews.worker_control FOR ALL TO wokker_yandex_runtime USING(true) WITH CHECK(true);
                GRANT SELECT ON wokker_vendor_reviews.worker_control TO wokker_yandex_runtime;
                GRANT UPDATE(last_result,last_attempt) ON wokker_vendor_reviews.worker_control TO wokker_yandex_runtime""")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT mode FROM wokker_vendor_reviews.worker_control WHERE singleton FOR SHARE")
            assert cur.fetchone()==("off",)
            cur.execute("UPDATE wokker_vendor_reviews.worker_control SET last_result='blocked',last_attempt=NOW() WHERE singleton")
        with admin,admin.cursor() as cur:
            cur.execute("GRANT UPDATE(mode) ON wokker_vendor_reviews.worker_control TO wokker_yandex_runtime")
        with pytest.raises(scope.Unavailable),connection():pass
        with admin,admin.cursor() as cur:
            cur.execute("REVOKE UPDATE(mode) ON wokker_vendor_reviews.worker_control FROM wokker_yandex_runtime")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT mode,last_result FROM wokker_vendor_reviews.worker_control")
            assert cur.fetchone()==("off","blocked")
        with admin,admin.cursor() as cur:
            cur.execute("DROP TABLE wokker_vendor_reviews.worker_control")
        # Actual new independently provisioned alert runtime DDL and exact ACL.
        with admin,admin.cursor() as cur:
            cur.execute((ROOT/"docs/sql/wokker-review-alert-worker-control-review.sql").read_text())
            cur.execute("INSERT INTO wokker_vendor_reviews.alert_worker_control VALUES(true,1,11,'off','00000000-0000-4000-8000-000000000001',NULL,NULL)")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT mode FROM wokker_vendor_reviews.alert_worker_control WHERE singleton FOR SHARE")
            assert cur.fetchone()==("off",)
            cur.execute("UPDATE wokker_vendor_reviews.alert_worker_control SET last_result='none',last_attempt=NOW() WHERE singleton")
        with admin,admin.cursor() as cur:
            cur.execute("GRANT UPDATE(epoch) ON wokker_vendor_reviews.alert_worker_control TO wokker_yandex_runtime")
        with pytest.raises(scope.Unavailable),connection():pass
        with admin,admin.cursor() as cur:
            cur.execute("REVOKE UPDATE(epoch) ON wokker_vendor_reviews.alert_worker_control FROM wokker_yandex_runtime")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT mode,last_result FROM wokker_vendor_reviews.alert_worker_control")
            assert cur.fetchone()==("off","none")
        with admin,admin.cursor() as cur:
            cur.execute("DROP TABLE wokker_vendor_reviews.alert_worker_control")
        # Separate scheduled ratings control: same narrow heartbeat-only ACL.
        with admin,admin.cursor() as cur:
            cur.execute((ROOT/"docs/sql/wokker-ratings-schedule-worker-control-review.sql").read_text())
            cur.execute("INSERT INTO wokker_yandex_ratings.schedule_worker_control VALUES(true,1,11,'off','00000000-0000-4000-8000-000000000001',NULL,NULL)")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT mode FROM wokker_yandex_ratings.schedule_worker_control WHERE singleton FOR SHARE")
            assert cur.fetchone()==("off",)
            cur.execute("UPDATE wokker_yandex_ratings.schedule_worker_control SET last_result='cycle_complete',last_attempt=NOW() WHERE singleton")
        with admin,admin.cursor() as cur:
            cur.execute("GRANT UPDATE(mode) ON wokker_yandex_ratings.schedule_worker_control TO wokker_yandex_runtime")
        with pytest.raises(scope.Unavailable),connection():pass
        with admin,admin.cursor() as cur:
            cur.execute("REVOKE UPDATE(mode) ON wokker_yandex_ratings.schedule_worker_control FROM wokker_yandex_runtime")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT mode,last_result FROM wokker_yandex_ratings.schedule_worker_control")
            assert cur.fetchone()==("off","cycle_complete")
        with admin,admin.cursor() as cur:
            cur.execute("DROP TABLE wokker_yandex_ratings.schedule_worker_control")
        # Optional correction migration must attest exactly the new relation
        # and permit only terminal state/receipt updates, never delete or re-key.
        with admin, admin.cursor() as cur:
            migration=(ROOT/"docs/sql/wokker-yandex-rating-corrections.sql").read_text()
            table=migration.split("-- BEGIN TABLE: isolated fixture only",1)[1].split("-- END TABLE",1)[0]
            policy=migration.split("-- BEGIN POLICY: isolated fixture only",1)[1].split("-- END POLICY",1)[0]
            cur.execute(table)
            cur.execute("ALTER TABLE wokker_yandex_ratings.correction OWNER TO wokker_yandex_storage")
            cur.execute(policy)
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""SELECT has_table_privilege(current_user,'wokker_yandex_ratings.correction','SELECT'),
                has_table_privilege(current_user,'wokker_yandex_ratings.correction','INSERT'),
                has_table_privilege(current_user,'wokker_yandex_ratings.correction','UPDATE'),
                has_table_privilege(current_user,'wokker_yandex_ratings.correction','DELETE'),
                has_column_privilege(current_user,'wokker_yandex_ratings.correction','state','UPDATE'),
                has_column_privilege(current_user,'wokker_yandex_ratings.correction','receipt','UPDATE'),
                has_column_privilege(current_user,'wokker_yandex_ratings.correction','content_hash','UPDATE')""")
            assert cur.fetchone()==(True,True,False,False,True,True,False)
        with admin, admin.cursor() as cur:
            cur.execute("GRANT UPDATE(content_hash) ON wokker_yandex_ratings.correction TO wokker_yandex_runtime")
        with pytest.raises(scope.Unavailable), connection():
            pass
        with admin, admin.cursor() as cur:
            cur.execute("REVOKE UPDATE(content_hash) ON wokker_yandex_ratings.correction FROM wokker_yandex_runtime")
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM wokker_yandex_ratings.correction")
            assert cur.fetchone()==(0,)
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT source FROM wokker_vendor_reviews.source_proof_gate")
            assert cur.fetchall()==[("vendor",)]
            cur.execute("INSERT INTO wokker_yandex_health.settings(revision,epoch,enabled) VALUES('00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002',false)")
            cur.execute("INSERT INTO wokker_yandex_health.status(source,state,owner_id,revision,generation,changed_at) VALUES('vendor','stopped',11,'00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002',NOW())")
            cur.execute("""INSERT INTO wokker_yandex_health.attempt(attempt_id,source,state,owner_id,revision,generation,credential_id,health_epoch,outcome) VALUES('00000000-0000-4000-8000-000000000003','vendor','source_unverified',11,'00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002','00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000002','suppressed')""")
            cur.execute("UPDATE wokker_yandex_health.attempt SET outcome='unconfirmed' WHERE source='vendor'")
            cur.execute("INSERT INTO wokker_vendor_reviews.daily_snapshot_all(report_date,start_date,end_date,observed_at) VALUES((NOW() AT TIME ZONE 'Europe/Moscow')::date,(NOW() AT TIME ZONE 'Europe/Moscow')::date-1,(NOW() AT TIME ZONE 'Europe/Moscow')::date-1,NOW())")
            cur.execute("INSERT INTO wokker_vendor_reviews.daily_counts_all(report_date,start_date,end_date,restaurant_key,source_date,low_count,high_count,all_count) SELECT report_date,start_date,end_date,'a',start_date,1,1,3 FROM wokker_vendor_reviews.daily_snapshot_all")
            cur.execute("SELECT all_count FROM wokker_vendor_reviews.daily_counts_all")
            assert cur.fetchone()==(3,)
            cur.execute("DELETE FROM wokker_vendor_reviews.daily_counts_all")
            cur.execute("DELETE FROM wokker_vendor_reviews.daily_snapshot_all")
            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.daily_counts")
            assert cur.fetchone()==(0,)
        # Actual terminal-unknown DDL/ACL body under the restricted storage
        # owner; minimal FK target fixtures intentionally expose only expected
        # rights. The full mTLS and claim schema is in the collector PG test.
        with admin,admin.cursor() as cur:
            cur.execute("""SET LOCAL ROLE wokker_yandex_storage;
                CREATE TABLE wokker_vendor_reviews.order_observation_auto_receipt(snapshot_sha256 text PRIMARY KEY,state text,acknowledged_at timestamptz);
                CREATE TABLE wokker_vendor_reviews.order_observation_alert_claim(observation_hash text PRIMARY KEY);
                ALTER TABLE wokker_vendor_reviews.order_observation_auto_receipt ENABLE ROW LEVEL SECURITY;
                ALTER TABLE wokker_vendor_reviews.order_observation_auto_receipt FORCE ROW LEVEL SECURITY;
                ALTER TABLE wokker_vendor_reviews.order_observation_alert_claim ENABLE ROW LEVEL SECURITY;
                ALTER TABLE wokker_vendor_reviews.order_observation_alert_claim FORCE ROW LEVEL SECURITY;
                CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_auto_receipt TO wokker_yandex_runtime USING(true) WITH CHECK(true);
                CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_alert_claim TO wokker_yandex_runtime USING(true) WITH CHECK(true);
                GRANT SELECT,INSERT ON wokker_vendor_reviews.order_observation_auto_receipt,wokker_vendor_reviews.order_observation_alert_claim TO wokker_yandex_runtime;
                GRANT UPDATE(state,acknowledged_at) ON wokker_vendor_reviews.order_observation_auto_receipt TO wokker_yandex_runtime;""")
            migration=(ROOT/"docs/sql/wokker-vendor-terminal-unknown.sql").read_text()
            table="CREATE TABLE wokker_vendor_reviews.order_observation_terminal_unknown"+migration.split("CREATE TABLE wokker_vendor_reviews.order_observation_terminal_unknown",1)[1].split("RESET ROLE;",1)[0]
            cur.execute(table);cur.execute("RESET ROLE")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("""SELECT has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_terminal_unknown','SELECT'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_terminal_unknown','INSERT'),
                has_any_column_privilege(current_user,'wokker_vendor_reviews.order_observation_terminal_unknown','UPDATE'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_terminal_unknown','DELETE')""")
            assert cur.fetchone()==(True,True,False,False)
        with admin,admin.cursor() as cur:
            cur.execute("GRANT UPDATE(decision_digest) ON wokker_vendor_reviews.order_observation_terminal_unknown TO wokker_yandex_runtime")
        with pytest.raises(scope.Unavailable),connection():pass
        with admin,admin.cursor() as cur:
            cur.execute("REVOKE UPDATE(decision_digest) ON wokker_vendor_reviews.order_observation_terminal_unknown FROM wokker_yandex_runtime")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM wokker_vendor_reviews.order_observation_terminal_unknown")
            assert cur.fetchone()==(0,)
        with admin,admin.cursor() as cur:
            cur.execute("DROP TABLE wokker_vendor_reviews.order_observation_terminal_unknown,wokker_vendor_reviews.order_observation_alert_claim,wokker_vendor_reviews.order_observation_auto_receipt")
        # Exact production #754 prior-day table/ACL body, under the same storage
        # owner. Actual isolated runtime connection executes the full _ATTEST,
        # not a mocked/minimal schema. Operator pre/post guard is separately
        # exercised in tests/test_vendor_prior_day_pg.py.
        with admin, admin.cursor() as cur:
            migration=(ROOT/"docs/sql/wokker-vendor-prior-day.sql").read_text()
            assert migration.count("DO $prior_guard$")==2 and migration.count("END $prior_guard$;")==2
            table="CREATE TABLE wokker_vendor_reviews.order_observation_prior_day_approval"+migration.split("CREATE TABLE wokker_vendor_reviews.order_observation_prior_day_approval",1)[1].split("RESET ROLE;",1)[0]
            cur.execute("SET LOCAL ROLE wokker_yandex_storage")
            cur.execute(table)
            cur.execute("RESET ROLE")
        with connection() as conn, conn.cursor() as cur:
            cur.execute("""SELECT current_user=session_user,
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_approval','SELECT'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_approval','INSERT'),
                has_any_column_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_approval','UPDATE'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_approval','DELETE'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_claim','SELECT'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_claim','INSERT'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_claim','UPDATE'),
                has_table_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_claim','DELETE'),
                has_column_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_claim','state','UPDATE'),
                has_column_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_claim','provider_receipt','UPDATE'),
                has_column_privilege(current_user,'wokker_vendor_reviews.order_observation_prior_day_claim','observation_hash','UPDATE')""")
            assert cur.fetchone()==(True,True,True,False,False,True,True,False,False,True,True,False)
            cur.execute("""INSERT INTO wokker_vendor_reviews.order_observation_prior_day_approval
                (approval_id,owner_id,decision_digest,route_sha256,grant_sha256,base_grant_sha256,not_before,until,entries)
                VALUES('10000000-0000-4000-8000-000000000001',11,repeat('a',64),repeat('b',64),repeat('c',64),repeat('d',64),NOW(),NOW()+interval '10 minutes','[["synthetic"]]')""")
            cur.execute("""INSERT INTO wokker_vendor_reviews.order_observation_prior_day_claim
                (observation_hash,receipt_id,owner_id,origin_receipt_sha256,manifest_sha256,proof_sha256,
                 route_sha256,binding_revision,chat_id,topic_id,claimed_at,state)
                VALUES(repeat('e',64),'10000000-0000-4000-8000-000000000002',11,repeat('f',64),repeat('a',64),
                 repeat('b',64),repeat('c',64),'10000000-0000-4000-8000-000000000003',-100,8,NOW(),'attempted')""")
            cur.execute("UPDATE wokker_vendor_reviews.order_observation_prior_day_claim SET state='sent',provider_receipt=123 WHERE observation_hash=repeat('e',64)")
            assert cur.rowcount==1
        # Every drift below must fail the full runtime role attestation, even
        # if the feature flags are OFF and even if only one pair member exists.
        drifts=(
            ("GRANT UPDATE(entries) ON wokker_vendor_reviews.order_observation_prior_day_approval TO wokker_yandex_runtime",
             "REVOKE UPDATE(entries) ON wokker_vendor_reviews.order_observation_prior_day_approval FROM wokker_yandex_runtime"),
            ("GRANT UPDATE(observation_hash) ON wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime",
             "REVOKE UPDATE(observation_hash) ON wokker_vendor_reviews.order_observation_prior_day_claim FROM wokker_yandex_runtime"),
            ("REVOKE UPDATE(provider_receipt) ON wokker_vendor_reviews.order_observation_prior_day_claim FROM wokker_yandex_runtime",
             "GRANT UPDATE(provider_receipt) ON wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime"),
            ("GRANT UPDATE ON wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime",
             "REVOKE UPDATE ON wokker_vendor_reviews.order_observation_prior_day_claim FROM wokker_yandex_runtime; GRANT UPDATE(state,provider_receipt) ON wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime"),
            ("GRANT DELETE ON wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime",
             "REVOKE DELETE ON wokker_vendor_reviews.order_observation_prior_day_claim FROM wokker_yandex_runtime"),
            ("ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_claim NO FORCE ROW LEVEL SECURITY",
             "ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_claim FORCE ROW LEVEL SECURITY"),
            ("ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_approval RENAME TO prior_approval_unexpected",
             "ALTER TABLE wokker_vendor_reviews.prior_approval_unexpected RENAME TO order_observation_prior_day_approval")
        )
        for alter,restore in drifts:
            with admin,admin.cursor() as cur:cur.execute(alter)
            with pytest.raises(scope.Unavailable), connection():
                pytest.fail("prior-day ACL/schema drift accepted")
            with admin,admin.cursor() as cur:cur.execute(restore)
            with connection() as conn,conn.cursor() as cur:
                cur.execute("SELECT state,provider_receipt FROM wokker_vendor_reviews.order_observation_prior_day_claim")
                assert cur.fetchone()==("sent",123)
        # Exact new ledger body and full actual runtime attestation.
        with admin,admin.cursor() as cur:
            migration=(ROOT/"docs/sql/wokker-yandex-proven-unsent-recovery.sql").read_text()
            assert migration.count("DO $recovery_guard$")==2 and migration.count("END $recovery_guard$;")==2
            table="CREATE TABLE wokker_yandex_ratings.proven_unsent_recovery"+migration.split("CREATE TABLE wokker_yandex_ratings.proven_unsent_recovery",1)[1].split("RESET ROLE;",1)[0]
            cur.execute("SET LOCAL ROLE wokker_yandex_storage")
            cur.execute(table)
            cur.execute("RESET ROLE")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("""SELECT has_table_privilege(current_user,'wokker_yandex_ratings.proven_unsent_recovery','SELECT'),
                has_table_privilege(current_user,'wokker_yandex_ratings.proven_unsent_recovery','INSERT'),
                has_table_privilege(current_user,'wokker_yandex_ratings.proven_unsent_recovery','UPDATE'),
                has_table_privilege(current_user,'wokker_yandex_ratings.proven_unsent_recovery','DELETE'),
                has_column_privilege(current_user,'wokker_yandex_ratings.proven_unsent_recovery','state','UPDATE'),
                has_column_privilege(current_user,'wokker_yandex_ratings.proven_unsent_recovery','receipt','UPDATE'),
                has_column_privilege(current_user,'wokker_yandex_ratings.proven_unsent_recovery','evidence_hash','UPDATE')""")
            assert cur.fetchone()==(True,True,False,False,True,True,False)
        for alter,restore in (
            ("GRANT UPDATE(evidence_hash) ON wokker_yandex_ratings.proven_unsent_recovery TO wokker_yandex_runtime",
             "REVOKE UPDATE(evidence_hash) ON wokker_yandex_ratings.proven_unsent_recovery FROM wokker_yandex_runtime"),
            ("REVOKE UPDATE(receipt) ON wokker_yandex_ratings.proven_unsent_recovery FROM wokker_yandex_runtime",
             "GRANT UPDATE(receipt) ON wokker_yandex_ratings.proven_unsent_recovery TO wokker_yandex_runtime"),
            ("ALTER TABLE wokker_yandex_ratings.proven_unsent_recovery NO FORCE ROW LEVEL SECURITY",
             "ALTER TABLE wokker_yandex_ratings.proven_unsent_recovery FORCE ROW LEVEL SECURITY")):
            with admin,admin.cursor() as cur:cur.execute(alter)
            with pytest.raises(scope.Unavailable),connection():pass
            with admin,admin.cursor() as cur:cur.execute(restore)
            with connection() as conn,conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM wokker_yandex_ratings.proven_unsent_recovery")
                assert cur.fetchone()==(0,)
        # Real PostgreSQL stores Windows line endings verbatim in dollar-quoted
        # bodies. Reproduce the five installed bodies, not a mock attestation.
        source=(ROOT/"docs/sql/wokker-yandex-dedicated.sql").read_text()
        guards=source.split("-- BEGIN GUARDS",1)[1].split("-- END GUARDS",1)[0].split("\n",1)[1]
        crlf=guards.replace("CREATE FUNCTION","CREATE OR REPLACE FUNCTION").replace("\n","\r\n")
        with admin,admin.cursor() as cur:
            cur.execute(crlf)
            cur.execute("SELECT p.proname,p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='wokker_yandex_acl'")
            assert dict(cur.fetchall())==scope._EXPECTED_GUARDS_CRLF
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT wokker_yandex_acl.owner_session(11,'owner-session'),wokker_yandex_acl.owner_session(11,'stale'),wokker_yandex_acl.owner_active(22),wokker_yandex_acl.topic_conflict(-100,8)")
            assert cur.fetchone()==(True,False,False,True)
            cur.execute("SELECT key FROM wokker_yandex_acl.active_points(NULL,NULL)")
            assert cur.fetchall()==[("a",)]
        with admin,admin.cursor() as cur:
            cur.execute(crlf.replace("u.is_super_admin IS TRUE","u.is_super_admin IS FALSE",1))
        with pytest.raises(scope.Unavailable), connection():
            pytest.fail("changed guard accepted")
        with admin,admin.cursor() as cur:
            cur.execute(crlf)
        for statement in ("SELECT password_hash FROM public.users","UPDATE public.users SET is_fired=true","SELECT token FROM public.web_sessions","SELECT * FROM wokker_yandex_collector.audit","DELETE FROM wokker_yandex_health.attempt","DELETE FROM wokker_yandex_health.status","UPDATE wokker_vendor_reviews.daily_counts_all SET all_count=0"):
            with pytest.raises(scope.Unavailable), connection() as conn, conn.cursor() as cur:
                cur.execute(statement)
        with admin,admin.cursor() as cur:
            cur.execute("GRANT SELECT ON public.users TO wokker_yandex_runtime")
        with pytest.raises(scope.Unavailable), connection():
            pytest.fail("role drift accepted")
        with admin,admin.cursor() as cur:
            cur.execute("REVOKE SELECT ON public.users FROM wokker_yandex_runtime")
            cur.execute("UPDATE public.users SET is_fired=true WHERE user_id=11")
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SELECT wokker_yandex_acl.owner_session(11,'owner-session')")
            assert cur.fetchone()==(False,)
    finally:
        admin.close()
