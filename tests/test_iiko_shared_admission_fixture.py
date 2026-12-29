"""Disposable PostgreSQL fixture only; no provider transport or real secrets."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import os
from pathlib import Path
from uuid import uuid4

import pytest

from utils.iiko_shared_admission_fixture import Authority, Gate, FLAG, METHODS
from utils.stoplists_outbox_fixture import FixtureStore, FLAG as STORE_FLAG

DSN=os.getenv("STOPLIST_OUTBOX_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv(STORE_FLAG)!="1",
                             reason="isolated fixture only")


@pytest.fixture
def lab(monkeypatch):
    store=FixtureStore(DSN)
    a=Authority(uuid4(),uuid4(),True,True,True)
    with store.transaction() as cur:
        cur.execute("SELECT to_regclass('public.iiko_shared_fixture_account')")
        assert cur.fetchone()==(None,)
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/iiko-shared-admission-fixture-only.sql").read_text())
        cur.execute("INSERT INTO public.iiko_shared_fixture_account(account,revision) VALUES(%s,%s)",
                    (str(a.account),str(a.revision)))
        for bucket in set(METHODS.values()):
            cur.execute("INSERT INTO public.iiko_shared_fixture_method(account,bucket) VALUES(%s,%s)",
                        (str(a.account),bucket))
    monkeypatch.setenv(FLAG,"1")
    yield Gate(store),a
    with store.transaction() as cur:
        cur.execute("DROP TABLE public.iiko_shared_fixture_attempt,public.iiko_shared_fixture_method,public.iiko_shared_fixture_account")


def claim(g,a,lane="stoplists",method="/api/1/stop_lists",request=None):
    return g.claim(a,lane,method,request or uuid4())


def test_default_off_unknown_authority_and_exact_method(lab,monkeypatch):
    g,a=lab
    assert claim(g,replace(a,shared_verified=False))[0]=="unqualified"
    assert claim(g,replace(a,owner_verified=False))[0]=="unqualified"
    assert claim(g,replace(a,revision=uuid4()))[0]=="unqualified"
    assert claim(g,a,method="/api/2/access_token")[0]=="unsupported"
    assert claim(g,a,method="https://invalid.example/api/1/stop_lists")[0]=="unsupported"
    assert claim(g,a,method="/api/1/terminal_groups/awake")[0]=="unsupported"
    monkeypatch.delenv(FLAG)
    assert claim(g,a)==("disabled",None)
    with g.store.transaction() as cur:
        cur.execute("SELECT count(*) FROM public.iiko_shared_fixture_attempt")
        assert cur.fetchone()==(0,)


def test_one_account_owner_concurrent_two_lanes(lab):
    g,a=lab
    def call(i):
        return claim(g,a,"sales","/api/reporting/v1/olap/get") if i%2 else claim(g,a)
    with ThreadPoolExecutor(max_workers=12) as pool:
        results=list(pool.map(call,range(24)))
    wins=[p for status,p in results if status=="granted"]
    assert len(wins)==1 and sum(status=="busy" for status,_ in results)==23
    permit=wins[0]
    assert g.finish(a,replace(permit,owner=uuid4()),"complete")=="mismatch"
    assert g.finish(a,permit,"complete")=="complete"
    assert claim(g,a,lane=permit.lane,method=permit.method,request=permit.request)[0]=="duplicate"
    assert claim(g,a)[0]=="held"  # account cooldown spans both lanes


def test_dictionary_shared_between_sales_and_stoplists(lab):
    g,a=lab
    _,p=claim(g,a,"sales","/api/1/organizations")
    assert g.finish(a,p,"complete")=="complete"
    # Advance only the disposable account cooldown, not method cooldown.
    with g.store.transaction() as cur:
        cur.execute("UPDATE public.iiko_shared_fixture_account SET not_before='-infinity'")
    assert claim(g,a,method="/api/1/terminal_groups")[0]=="waiting"
    assert claim(g,a)[0]=="granted"


def test_expired_unknown_owner_cannot_be_replayed(lab):
    g,a=lab
    _,p=claim(g,a)
    with g.store.transaction() as cur:
        cur.execute("UPDATE public.iiko_shared_fixture_account SET lease_until=clock_timestamp()-interval '1 second'")
    assert claim(g,a,"sales","/api/v2/access_token")[0]=="uncertain"
    assert g.finish(a,p,"complete")=="uncertain"
    assert claim(g,a)[0]=="uncertain"
    assert g.finish(a,p,"limited",retry_after=120)=="duplicate"
    with g.store.transaction() as cur:
        cur.execute("SELECT held, owner::text, not_before FROM public.iiko_shared_fixture_account")
        old=cur.fetchone()
    assert old[0] and old[1]==str(p.owner)
    assert g.finish(a,p,"limited",retry_after=999)=="duplicate"
    with g.store.transaction() as cur:
        cur.execute("SELECT held,owner::text,not_before FROM public.iiko_shared_fixture_account")
        assert cur.fetchone()==old


def test_429_shared_hold_and_unknown_completion(lab):
    g,a=lab
    _,p=claim(g,a)
    assert g.finish(a,p,"limited",retry_after=None)=="limited"
    with g.store.transaction() as cur:
        cur.execute("SELECT not_before>=clock_timestamp()+interval '59 seconds',owner IS NULL FROM public.iiko_shared_fixture_account")
        assert cur.fetchone()==(True,True)
    assert claim(g,a,"sales","/api/v2/access_token")[0]=="held"
    with g.store.transaction() as cur:
        cur.execute("UPDATE public.iiko_shared_fixture_account SET not_before='-infinity'")
    _,p2=claim(g,a,"sales","/api/v2/access_token")
    assert p2 and g.finish(a,p2,"unknown")=="uncertain"
    assert claim(g,a)[0] in ("busy","uncertain")
