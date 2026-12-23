"""Explicit disposable PostgreSQL test for operator-only migration (never run in app).

Requires psql, WOKKER_REVIEW_MIGRATION_TEST_DSN pointing to loopback
database wokker_review_migration_test, and DB test admin that can create roles.
No production DSN and no database creation. CI service creates a fresh DB.
"""
import os
from pathlib import Path
import subprocess
from urllib.parse import urlsplit
from uuid import uuid4

import pytest

DSN=os.getenv("WOKKER_REVIEW_MIGRATION_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN,reason="dedicated migration fixture required")
ROOT=Path(__file__).resolve().parents[1]
SQL=(ROOT/"ops/iiko_home_links/provision.sql").read_text(encoding="utf-8")

def test_migration():
    url=urlsplit(DSN)
    assert url.scheme=="postgresql" and url.hostname=="127.0.0.1" and url.path=="/wokker_review_migration_test"
    assert not url.query and not url.fragment
    suffix=uuid4().hex[:12]
    owner="test_link_owner_"+suffix
    runtime="test_link_app_"+suffix
    outsider="test_link_out_"+suffix
    def run(sql,expected=True):
        result=subprocess.run(["psql","--no-psqlrc","--quiet","-At","--set=ON_ERROR_STOP=1",
                               "--dbname="+DSN],input=sql,text=True,capture_output=True,timeout=45)
        if expected and result.returncode:
            # Do not echo DSN; SQL body contains synthetic data only.
            raise AssertionError(result.stderr[:2000])
        assert (result.returncode==0)==expected
        return result.stdout.strip()
    def as_role(role,sql,expected=True):
        return run(f"SET ROLE {role};\n"+sql,expected)
    crafted=SQL.replace("REPLACE_WITH_VERIFIED_RUNTIME_ROLE",runtime)
    assert run("SELECT count(*) FROM pg_namespace WHERE nspname='wokker_review_private';")=="0"
    try:
        # Roles created only in this explicitly disposable DB's test runner.
        run(f"CREATE ROLE {owner} NOLOGIN; CREATE ROLE {runtime} LOGIN; CREATE ROLE {outsider} LOGIN; "
            f"GRANT CREATE,TEMPORARY ON DATABASE wokker_review_migration_test TO {owner};")
        as_role(owner,SQL,False)
        assert run("SELECT count(*) FROM pg_namespace WHERE nspname='wokker_review_private';")=="0"
        run(crafted,False)  # migration executor is LOGIN admin, not designated owner
        # An ordinary login cannot be able to assume the supposedly isolated owner.
        run(f"GRANT {owner} TO {outsider};")
        as_role(owner,crafted,False)
        run(f"REVOKE {owner} FROM {outsider};")
        as_role(owner,crafted)
        as_role(owner,crafted)
        payload="""INSERT INTO wokker_review_private.roster_link_review
          (approval_id,actor_uid,base_digest,point_key,organization_id,staff_id,remote_id,code_digest,
           source_checked_at,effective_from,expires_on)
          VALUES ('00000000-0000-4000-8000-000000000001',1,repeat('a',64),'demo',
                  '00000000-0000-4000-8000-000000000002',2,'00000000-0000-4000-8000-000000000003',
                  repeat('b',64),clock_timestamp(),(clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date,
                  (clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date);"""
        as_role(runtime,payload)
        assert as_role(runtime,"SELECT count(*) FROM wokker_review_private.roster_link_review;")=="1"
        probe=(ROOT/"ops/iiko_home_links/backend_role.sql").read_text()
        probe_record=as_role(runtime,"BEGIN READ ONLY; SELECT row_to_json(t) FROM ("+probe.strip().rstrip(";")+") t; ROLLBACK;")
        import json
        report=json.loads(probe_record)
        assert report["effective_role"]==runtime and report["private_select"] and report["private_insert"]
        assert report["private_rls_forced"] and not report["private_update"]
        assert not report["effective_superuser"] and not report["effective_bypass_rls"] and not report["private_schema_create"]
        audit=(ROOT/"ops/iiko_home_links/postflight.sql").read_text().replace("REPLACE_WITH_VERIFIED_BACKEND_ROLE",runtime)
        outcome=run("BEGIN READ ONLY; SELECT row_to_json(t) FROM ("+audit.strip().rstrip(";")+") t; ROLLBACK;")
        app=next(q for q in map(json.loads,outcome.splitlines()) if q["role_name"]==runtime)
        assert app["rls_enabled"] and app["rls_forced"] and app["only_app_select_insert_policies"]
        assert app["no_public_schema_acl"] and app["no_public_table_acl"] and app["no_public_column_acl"]
        assert app["any_select"] and app["any_insert"] and not app["any_update"] and not app["other_table_power"]
        assert as_role(owner,"SELECT count(*) FROM wokker_review_private.roster_link_review;")=="0" # FORCE RLS
        for clause in ("UPDATE wokker_review_private.roster_link_review SET staff_id=5",
                       "DELETE FROM wokker_review_private.roster_link_review",
                       "TRUNCATE wokker_review_private.roster_link_review",
                       "ALTER TABLE wokker_review_private.roster_link_review DISABLE TRIGGER roster_link_immutable"):
            as_role(runtime,clause+";",False)
        as_role(outsider,"SELECT count(*) FROM wokker_review_private.roster_link_review;",False)
        as_role(owner,crafted) # idempotent on nonempty private data
        assert as_role(runtime,"SELECT count(*) FROM wokker_review_private.roster_link_review;")=="1"
        # Deliberate security drift under trusted owner; replay must reject, not silently repair.
        as_role(owner,"ALTER TABLE wokker_review_private.roster_link_review DISABLE TRIGGER roster_link_immutable;")
        as_role(owner,crafted,False)
        as_role(owner,"ALTER TABLE wokker_review_private.roster_link_review ENABLE TRIGGER roster_link_immutable;")
        as_role(owner,f"GRANT USAGE ON SCHEMA wokker_review_private TO {outsider};")
        as_role(owner,crafted,False)
        as_role(owner,f"REVOKE USAGE ON SCHEMA wokker_review_private FROM {outsider};")
        as_role(owner,"DROP INDEX wokker_review_private.roster_link_point_lookup;")
        as_role(owner,crafted,False)
        as_role(owner,"CREATE INDEX roster_link_point_lookup ON wokker_review_private.roster_link_review(base_digest,point_key,staff_id);")
        as_role(owner,crafted)
        assert as_role(runtime,"SELECT count(*) FROM wokker_review_private.roster_link_review;")=="1"
    finally:
        # Disposable fixture cleanup only. Never invoke against real database.
        run(f"DROP SCHEMA IF EXISTS wokker_review_private CASCADE; "
            f"REVOKE CREATE,TEMPORARY ON DATABASE wokker_review_migration_test FROM {owner}; "
            f"DROP ROLE IF EXISTS {runtime},{outsider},{owner};")
