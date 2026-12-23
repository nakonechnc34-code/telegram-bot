"""Isolated preflight tests; no production DB or network."""
from concurrent.futures import ThreadPoolExecutor
import os
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor
import pytest

from utils import iiko_runtime_preflight as probe

DSN=os.getenv("WOKKER_REVIEW_PREFLIGHT_TEST_DSN")


def test_process_single_flight_and_cooldown(monkeypatch):
    clock=[100.]
    monkeypatch.setattr(probe,"_running",False)
    monkeypatch.setattr(probe,"_not_before",0.)
    monkeypatch.setattr(probe,"monotonic",lambda:clock[0])
    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(lambda _:probe.acquire(),range(20)))==1
    clock[0]+=61
    assert not probe.acquire()  # in flight, even if cooldown elapsed
    probe.release()
    assert probe.acquire()
    probe.release()
    assert not probe.acquire()
    clock[0]+=60
    assert probe.acquire()
    probe.release()


def test_verdict_is_coarse():
    flags=dict.fromkeys((*probe._ROLE_KEYS,*probe._REFERENCE_KEYS),False)
    flags.update(same_login=True,can_login=True,existing_snapshot_select=True,existing_snapshot_insert=True,
                 effective_role="never-return",login_role="never-return")
    assert probe.verdict(flags)=="restricted_candidate"
    assert probe.verdict(dict(flags,can_login=False))=="privileged_or_shared"
    assert probe.verdict(dict(flags,can_login=None))=="operator_review"
    assert probe.verdict(dict(flags,private_schema_exists=True))=="operator_review"
    assert probe.verdict(dict(flags,current_database_owner=True))=="privileged_or_shared"
    assert probe.verdict(dict(flags,snapshot_grantable=True))=="privileged_or_shared"
    assert probe.verdict(dict(flags,existing_snapshot_insert=None))=="operator_review"


@pytest.mark.skipif(not DSN,reason="dedicated preflight PostgreSQL fixture required")
def test_actual_role_and_dedicated_transaction():
    parsed=urlsplit(DSN)
    assert parsed.scheme=="postgresql" and parsed.hostname=="127.0.0.1" and parsed.path=="/wokker_review_preflight_test"
    assert not parsed.query and not parsed.fragment
    role="synthetic_preflight_"+uuid4().hex[:12]
    con=psycopg2.connect(DSN); con.autocommit=True
    with con.cursor() as c:
        # Refuse nonempty database or accidental reuse.
        c.execute("""SELECT to_regclass('public.wokker_schedule_snapshot') IS NULL
                     AND NOT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname='wokker_review_private')""")
        assert c.fetchone()[0] is True
        c.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")
        assert c.fetchone()[0] is True  # disposable fixture admin only
    def runtime():
        db=psycopg2.connect(DSN);db.autocommit=True
        with db.cursor() as c:
            c.execute(sql.SQL("SET SESSION AUTHORIZATION {}").format(sql.Identifier(role)))
        db.set_session(readonly=True,autocommit=False)
        return db
    def prepared(db):
        c=db.cursor(cursor_factory=RealDictCursor)
        c.execute("SET LOCAL statement_timeout='2s'")
        return c
    db1=db2=None
    try:
        with con.cursor() as c:
            c.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(role)))
            # Only disposable new database; never change public ACL in production.
            c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            c.execute("CREATE TABLE public.wokker_schedule_snapshot(id integer)")
            c.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role)))
            c.execute(sql.SQL("GRANT SELECT, INSERT ON public.wokker_schedule_snapshot TO {}").format(sql.Identifier(role)))
        db1=runtime();db2=runtime()
        with prepared(db1) as cur:
            cur.execute("SELECT current_setting('transaction_read_only') AS ro,current_setting('statement_timeout') AS timeout")
            assert cur.fetchone()=={"ro":"on","timeout":"2s"}
            v=probe.inspect(cur)
            assert v=="restricted_candidate" and role not in v and v in probe.VERDICTS
            with prepared(db2) as second:
                with pytest.raises(probe.PreflightBusy):probe.inspect(second)
            db2.rollback()
        db1.rollback()
        with prepared(db2) as cur:
            assert probe.inspect(cur)=="restricted_candidate"
        db2.rollback()
        with db2.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET LOCAL statement_timeout='3s'")
            with pytest.raises(probe.PreflightUnavailable):probe.inspect(cur)
        db2.rollback()
        with con.cursor() as c:
            c.execute(sql.SQL("GRANT SELECT ON public.wokker_schedule_snapshot TO {} WITH GRANT OPTION").format(sql.Identifier(role)))
        with prepared(db2) as cur:assert probe.inspect(cur)=="privileged_or_shared"
        db2.rollback()
        with con.cursor() as c:
            c.execute(sql.SQL("REVOKE GRANT OPTION FOR SELECT ON public.wokker_schedule_snapshot FROM {}").format(sql.Identifier(role)))
            c.execute("CREATE SCHEMA wokker_review_private")
        with prepared(db2) as cur:assert probe.inspect(cur)=="operator_review"
        db2.rollback()
        with con.cursor() as c: c.execute("DROP SCHEMA wokker_review_private")
        with psycopg2.connect(DSN) as higher:
            higher.set_session(readonly=True)
            with prepared(higher) as cur:
                assert probe.inspect(cur)=="privileged_or_shared"
        higher.close()
    finally:
        for db in (db1,db2):
            if db is not None:db.close()
        with con.cursor() as c:
            c.execute("DROP SCHEMA IF EXISTS wokker_review_private")
            c.execute("DROP TABLE IF EXISTS public.wokker_schedule_snapshot")
            c.execute(sql.SQL("REVOKE USAGE ON SCHEMA public FROM {}").format(sql.Identifier(role)))
            c.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        con.close()
