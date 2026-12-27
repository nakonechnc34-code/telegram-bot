"""Isolated PostgreSQL rehearsal of the unwired Sales read guard (no provider)."""
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import os

import psycopg2
from psycopg2 import sql
import pytest

from utils import sales_iiko_read_guard as guard


def test_default_off_never_touches_database():
    class Forbidden:
        def execute(self,*args,**kwargs):
            raise AssertionError("disabled guard must not touch the database")
    assert guard.claim(Forbidden(),uuid4(),uuid4(),uuid4(),"preview")==("disabled",None)
    assert guard.claim(Forbidden(),uuid4(),uuid4(),uuid4(),"background",enabled="1")==("disabled",None)


@pytest.fixture
def isolated_guard():
    dsn=os.getenv("SALES_TEST_DSN")
    if not dsn:
        pytest.skip("requires disposable Sales PostgreSQL")
    url=urlsplit(dsn)
    assert url.scheme=="postgresql" and url.hostname=="127.0.0.1" and url.path=="/sales_test"
    schema="sales_guard_"+uuid4().hex
    scope=uuid4()
    setup=psycopg2.connect(dsn)
    setup.autocommit=True
    with setup.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

    @contextmanager
    def transaction():
        conn=psycopg2.connect(dsn)
        try:
            with conn,conn.cursor() as cur:
                cur.execute(sql.SQL("SET LOCAL search_path TO {},pg_catalog").format(sql.Identifier(schema)))
                cur.execute("SET LOCAL statement_timeout='5s'")
                yield cur
        finally:
            conn.close()

    try:
        with transaction() as cur:
            # Only the columns consumed by the draft; no working data.
            cur.execute("CREATE TABLE sales_iiko_schedule(state text,next_attempt timestamptz)")
            cur.execute("CREATE TABLE wokker_iiko_account_hold(scope uuid PRIMARY KEY,not_before timestamptz)")
            draft=Path(__file__).resolve().parents[1]/"docs/sql/wokker-sales-iiko-read-guard.sql"
            cur.execute(draft.read_text())
            cur.execute("INSERT INTO wokker_sales_iiko_read_scope(scope) VALUES(%s)",(str(scope),))
            cur.execute("INSERT INTO wokker_iiko_account_hold VALUES(%s,'-infinity')",(str(scope),))
        yield transaction,scope
    finally:
        try:
            with setup.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        finally:
            setup.close()


def grant(cur,scope,kind,token=None,owner=None):
    token=token or uuid4()
    owner=owner or uuid4()
    decision,deadline=guard.claim(cur,scope,token,owner,kind,enabled=True)
    return decision,deadline,token,owner


def test_exclusive_preview_is_atomic_before_and_after_commit(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        status,deadline,token,owner=grant(cur,scope,"preview")
        assert status=="granted" and deadline is not None
        # A concurrent worker cannot see a half-committed reservation as free.
        with tx() as other:
            assert grant(other,scope,"background")[0]=="unavailable"
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="busy"
        assert grant(cur,scope,"preview")[0]=="busy"
        assert guard.finish_proven(cur,scope,token,uuid4(),proof="joined") is False
        assert guard.finish_proven(cur,scope,token,owner,proof="joined") is True
        assert guard.finish_proven(cur,scope,token,owner,proof="joined") is False
        assert grant(cur,scope,"preview",token,owner)[0]=="consumed"
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="granted"


def test_two_background_slots_do_not_admit_preview_or_third_slot(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        a=grant(cur,scope,"background")
        b=grant(cur,scope,"background")
        assert a[0]==b[0]=="granted"
        assert grant(cur,scope,"background")[0]=="busy"
        assert grant(cur,scope,"preview")[0]=="busy"
        assert guard.finish_proven(cur,scope,a[2],a[3],proof="joined")
        assert grant(cur,scope,"preview")[0]=="busy"
        assert guard.finish_proven(cur,scope,b[2],b[3],proof="joined")
    with tx() as cur:
        assert grant(cur,scope,"preview")[0]=="granted"


@pytest.mark.parametrize("kind",["preview","background"])
def test_account_and_global_rate_pause_are_authoritative(isolated_guard,kind):
    tx,scope=isolated_guard
    with tx() as cur:
        cur.execute("INSERT INTO sales_iiko_schedule VALUES('rate_limited',clock_timestamp()+interval '60 seconds')")
        assert grant(cur,scope,kind)[0]=="paused"
        cur.execute("UPDATE sales_iiko_schedule SET next_attempt=clock_timestamp()-interval '1 second'")
        cur.execute("UPDATE wokker_iiko_account_hold SET not_before='infinity' WHERE scope=%s",(str(scope),))
        assert grant(cur,scope,kind)[0]=="paused"
        cur.execute("DELETE FROM wokker_iiko_account_hold WHERE scope=%s",(str(scope),))
        assert grant(cur,scope,kind)[0]=="unavailable"
        cur.execute("INSERT INTO wokker_iiko_account_hold VALUES(%s,'-infinity')",(str(scope),))
        assert grant(cur,scope,kind)[0]=="granted"
        # The guard never rewrites the pre-existing scheduler or hold.
        cur.execute("SELECT state FROM sales_iiko_schedule")
        assert cur.fetchall()==[("rate_limited",)]


def test_expired_running_schedule_is_not_termination_proof(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        cur.execute("INSERT INTO sales_iiko_schedule VALUES('running',clock_timestamp()-interval '2 minutes')")
        assert grant(cur,scope,"preview")[0]=="busy"
        cur.execute("SELECT state FROM sales_iiko_schedule")
        assert cur.fetchone()==("running",)
        # Explicit fixture simulates a separate, verified worker completion.
        cur.execute("UPDATE sales_iiko_schedule SET state='unchanged'")
        assert grant(cur,scope,"preview")[0]=="granted"


@pytest.mark.parametrize("first_kind",["preview","background"])
def test_expiration_without_join_is_uncertain_not_an_automatic_takeover(isolated_guard,first_kind):
    tx,scope=isolated_guard
    with tx() as cur:
        status,deadline,token,owner=grant(cur,scope,first_kind)
        assert status=="granted"
        cur.execute("SELECT extract(epoch FROM(deadline-admitted_at)) FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()[0]==58
    # Another observer sees the time boundary pass. No real wait or HTTP.
    with tx() as cur:
        cur.execute("UPDATE wokker_sales_iiko_read_scope SET observed_at=%s+interval '1 second' WHERE scope=%s",
                    (deadline,str(scope)))
        assert grant(cur,scope,"preview")[0]=="uncertain"
        assert grant(cur,scope,"background")[0]=="uncertain"
        cur.execute("SELECT state,deadline FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()==("uncertain",deadline)
        assert guard.finish_proven(cur,scope,token,owner,proof="outer_timeout") is False
        assert guard.finish_proven(cur,scope,token,uuid4(),proof="joined") is False
        # Trusted caller can now provide actual synthetic termination proof.
        assert guard.finish_proven(cur,scope,token,owner,proof="joined")
    with tx() as cur:
        assert grant(cur,scope,first_kind,token,owner)[0]=="consumed"
        assert grant(cur,scope,"preview")[0]=="granted"


def test_explicit_unknown_never_retries_and_exact_retirement_can_release(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        _,deadline,token,owner=grant(cur,scope,"preview")
        assert guard.finish_proven(cur,scope,token,owner,proof="owner_retired") is False
        assert guard.mark_uncertain(cur,scope,token,uuid4()) is False
        assert guard.mark_uncertain(cur,scope,token,owner) is True
        assert guard.mark_uncertain(cur,scope,token,owner) is True
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="uncertain"
        assert grant(cur,scope,"preview")[0]=="uncertain"
        cur.execute("SELECT deadline FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()[0]==deadline
        assert guard.finish_proven(cur,scope,token,uuid4(),proof="owner_retired") is False
        # Synthetic independent proof of exact process retirement. No runtime
        # entry point exists that can manufacture this proof from a timeout.
        assert guard.finish_proven(cur,scope,token,owner,proof="owner_retired")
        assert grant(cur,scope,"preview",token,owner)[0]=="consumed"
        assert grant(cur,scope,"preview")[0]=="granted"


def test_committed_permit_not_started_has_explicit_terminal_receipt(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        status,_,token,owner=grant(cur,scope,"preview")
        assert status=="granted"
    with tx() as cur:
        assert guard.finish_proven(cur,scope,token,owner,proof="not_started")
        assert grant(cur,scope,"preview",token,owner)[0]=="consumed"
        cur.execute("SELECT state,terminal_proof FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()==("terminal","not_started")


def test_draft_provisions_no_public_api_policy_or_public_grant(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        cur.execute("""
            SELECT relrowsecurity,NOT EXISTS(
              SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
              WHERE a.grantee=0
            )
            FROM pg_class c
            WHERE c.oid IN ('wokker_sales_iiko_read_scope'::regclass,'wokker_sales_iiko_read_permit'::regclass)
        """)
        assert cur.fetchall()==[(True,True),(True,True)]
