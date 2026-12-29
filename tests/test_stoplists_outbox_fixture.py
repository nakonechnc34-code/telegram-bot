"""Disposable PostgreSQL lab only; tests must never run against live data."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import os
from pathlib import Path
import psycopg2
import pytest
from utils.iiko_stoplists_source import Scope,ItemKey,ProductLabel,Transition
from utils.stoplists_preview import SummaryPoint
from utils.stoplists_outbox_fixture import (
    FixtureStore,RecipientGrant,OutboxError,MockOutcome,ScriptedMockSender,dispatch_one,FLAG)

DSN=os.getenv("STOPLIST_OUTBOX_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv(FLAG)!="1",reason="explicit disposable stop-list outbox PG lab only")
STAMP=datetime(2026,12,29,11,32,tzinfo=timezone.utc)
ROUTE="55555555-5555-5555-5555-555555555555"
POINTS=[{"key":"city","name":"Москва-Сити","territory":"10"},{"key":"ocean","name":"Океания","territory":"10"}]
PLAN={"territory":"10","restaurants":["city","ocean"],"chat":"-1001234567890","topic":"42",
      "time":"14:32","days":[2,3],"report":True,"monitor":True}
GRANT=RecipientGrant(PLAN["chat"],PLAN["topic"],True,True)
SCOPE=Scope("11111111-1111-1111-1111-111111111111","22222222-2222-2222-2222-222222222222")
DISH=ProductLabel("Вок с курицей")
ADDON=ProductLabel("курица",kind="modifier")
RECEIPT="mock:"+"a"*32


def events(gen=1):
    return tuple(Transition(SCOPE,"city",ItemKey(key),label,"AVAILABLE","STOP",Decimal("0"),None,STAMP,gen)
        for key,label in (("33333333-3333-3333-3333-333333333333",DISH),
                          ("44444444-4444-4444-4444-444444444444",ADDON)))


@pytest.fixture
def store():
    fixture=FixtureStore(DSN)
    with fixture.transaction() as cur:
        cur.execute("SELECT to_regclass('public.stoplists_outbox_draft'),to_regclass('public.stoplists_outbox_event_keys')")
        assert cur.fetchone()==(None,None)
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/stoplists-outbox-review-only.sql").read_text())
    yield fixture
    with fixture.transaction() as cur:
        cur.execute("DROP TABLE public.stoplists_outbox_event_keys,public.stoplists_outbox_draft")
        cur.execute("DROP FUNCTION IF EXISTS public.fixture_fail_event(),public.fixture_fail_receipt()")


def rows(store):
    with store.transaction() as cur:
        cur.execute("SELECT id::text,state,attempts,receipt,body,diagnostic_code FROM public.stoplists_outbox_draft ORDER BY created_at,id")
        return cur.fetchall()


def test_gate_and_recipient_scope(store,monkeypatch):
    with pytest.raises(OutboxError,match="invalid_fixture_dsn"):
        FixtureStore("host=example.invalid dbname=stoplists_outbox_test user=stoplists_fixture port=5432")
    with pytest.raises(OutboxError,match="recipient_unconfirmed"):
        store.enqueue_events(RecipientGrant(GRANT.chat,GRANT.topic,False,True),PLAN,POINTS,events())
    with pytest.raises(OutboxError,match="recipient_mismatch"):
        store.enqueue_events(RecipientGrant(GRANT.chat,"43",True,True),PLAN,POINTS,events())
    assert store.enqueue_events(GRANT,{**PLAN,"monitor":False},POINTS,events()) is None
    assert store.enqueue_summary(GRANT,ROUTE,{**PLAN,"report":False},POINTS,STAMP,()) is None
    assert rows(store)==[]
    with monkeypatch.context() as m:
        m.delenv(FLAG)
        with pytest.raises(OutboxError,match="fixture_off"):store.claim(GRANT,STAMP)


def test_overlapping_event_batches_and_exact_recipient_dedupe(store):
    a,b=events()
    one=store.enqueue_events(GRANT,PLAN,POINTS,(a,))
    two=store.enqueue_events(GRANT,PLAN,POINTS,(a,b))
    assert one and two and one!=two
    assert store.enqueue_events(GRANT,PLAN,POINTS,(a,b)) is None
    r=rows(store)
    assert "• Вок с курицей" in r[0][4] and "• Доп. курица" not in r[0][4]
    assert "• Доп. курица" in r[1][4] and "• Вок с курицей" not in r[1][4]
    other=RecipientGrant(GRANT.chat,"43",True,True)
    assert store.enqueue_events(other,{**PLAN,"topic":"43"},POINTS,(a,b))
    assert len(rows(store))==3


def test_daily_slot_single_route_per_recipient_and_stale_not_empty(store):
    snapshot=(SummaryPoint("city",(DISH,)),SummaryPoint("ocean",None))
    assert store.enqueue_summary(GRANT,ROUTE,{**PLAN,"monitor":False},POINTS,STAMP,snapshot)
    assert store.enqueue_summary(GRANT,ROUTE,{**PLAN,"time":"14:00"},POINTS,STAMP,snapshot) is None
    body=rows(store)[0][4]
    assert "⚠️ Свежесть не подтверждена:\nОкеания" in body and "Без стопов:" not in body
    assert store.enqueue_summary(GRANT,ROUTE,PLAN,POINTS,STAMP+timedelta(days=1),snapshot)
    assert len(rows(store))==2


def test_concurrent_claim_one_winner_and_receipt_cas(store):
    assert store.enqueue_events(GRANT,PLAN,POINTS,events())
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims=list(pool.map(lambda _:store.claim(GRANT,STAMP),range(2)))
    claimed=[c for c in claims if c]
    assert len(claimed)==1
    claim=claimed[0]
    assert store.complete(GRANT,claim,MockOutcome("accepted",RECEIPT))=="sent"
    assert store.complete(GRANT,claim,MockOutcome("accepted",RECEIPT))=="conflict"
    assert rows(store)[0][1:4]==("sent",1,RECEIPT)
    assert store.claim(GRANT,STAMP) is None
    assert store.enqueue_events(GRANT,PLAN,POINTS,events()) is None


def test_uncertain_and_expired_never_repeat(store):
    assert store.enqueue_events(GRANT,PLAN,POINTS,events())
    sender=ScriptedMockSender(["raise"])
    assert dispatch_one(store,GRANT,sender,STAMP)=="uncertain"
    assert dispatch_one(store,GRANT,sender,STAMP)=="empty"
    assert len(sender.calls)==1
    assert store.enqueue_events(GRANT,PLAN,POINTS,events()) is None
    assert store.enqueue_events(GRANT,PLAN,POINTS,events(2))
    claim=store.claim(GRANT,STAMP,lease_seconds=10)
    assert store.quarantine_expired(GRANT,STAMP+timedelta(seconds=10))==1
    assert store.complete(GRANT,claim,MockOutcome("accepted",RECEIPT))=="conflict"
    assert store.claim(GRANT,STAMP+timedelta(seconds=20)) is None
    assert [r[1] for r in rows(store)]==["uncertain","uncertain"]


def test_proven_not_sent_bounded_retry_and_invalid_receipt_hold(store):
    assert store.enqueue_events(GRANT,PLAN,POINTS,events())
    sender=ScriptedMockSender([MockOutcome("definitely_not_sent")]*3)
    assert [dispatch_one(store,GRANT,sender,STAMP) for _ in range(3)]==["ready","ready","failed"]
    assert rows(store)[0][1:4]==("failed",3,None)
    assert dispatch_one(store,GRANT,sender,STAMP)=="empty"
    assert store.enqueue_events(GRANT,PLAN,POINTS,events(2))
    fake=ScriptedMockSender([MockOutcome("accepted","not-a-mock-receipt")])
    assert dispatch_one(store,GRANT,fake,STAMP)=="uncertain"
    assert rows(store)[1][3] is None


def test_rollback_of_event_reservation_and_receipt_commit_failure(store):
    with store.transaction() as cur:
        cur.execute("""CREATE FUNCTION public.fixture_fail_event() RETURNS trigger LANGUAGE plpgsql AS
            $$ BEGIN RAISE EXCEPTION 'fixture failure'; END $$;
            CREATE TRIGGER fixture_fail_event BEFORE INSERT ON public.stoplists_outbox_event_keys
            FOR EACH ROW EXECUTE FUNCTION public.fixture_fail_event();""")
    with pytest.raises(psycopg2.DatabaseError):store.enqueue_events(GRANT,PLAN,POINTS,events())
    assert rows(store)==[]
    with store.transaction() as cur:
        cur.execute("SELECT count(*) FROM public.stoplists_outbox_event_keys")
        assert cur.fetchone()==(0,)
        cur.execute("DROP TRIGGER fixture_fail_event ON public.stoplists_outbox_event_keys")
    assert store.enqueue_events(GRANT,PLAN,POINTS,events())
    with store.transaction() as cur:
        cur.execute("""CREATE FUNCTION public.fixture_fail_receipt() RETURNS trigger LANGUAGE plpgsql AS
            $$ BEGIN IF NEW.state='sent' THEN RAISE EXCEPTION 'fixture receipt failure'; END IF; RETURN NEW; END $$;
            CREATE TRIGGER fixture_fail_receipt BEFORE UPDATE ON public.stoplists_outbox_draft
            FOR EACH ROW EXECUTE FUNCTION public.fixture_fail_receipt();""")
    sender=ScriptedMockSender([MockOutcome("accepted",RECEIPT)])
    with pytest.raises(psycopg2.DatabaseError):dispatch_one(store,GRANT,sender,STAMP)
    assert rows(store)[0][1:4]==("claimed",1,None)
    assert store.quarantine_expired(GRANT,STAMP+timedelta(seconds=60))==1
    assert dispatch_one(store,GRANT,sender,STAMP+timedelta(seconds=60))=="empty"
    assert len(sender.calls)==1 and rows(store)[0][1]=="uncertain"

# Integrated fixture: all network responses remain synthetic, database is local.
@pytest.fixture
def runtime_store(store):
    from utils.stoplists_runtime_fixture import FixtureScheduler
    with store.transaction() as cur:
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/stoplists-runtime-fixture-only.sql").read_text())
    yield FixtureScheduler(store)
    with store.transaction() as cur:
        cur.execute("DROP TABLE public.stoplists_runtime_fixture_state,public.stoplists_runtime_fixture_owner")


def test_runtime_atomic_baseline_event_summary_and_dispatch(runtime_store,monkeypatch):
    from dataclasses import replace
    from tests.test_iiko_stoplists_adapter import MockBroker, PLAN as SOURCE, PROOF, proof, LABELS, SCOPES, PRODUCT
    from utils.iiko_stoplists_adapter import start, Method
    from utils.stoplists_runtime_fixture import READ_FLAG, DISPATCH_FLAG
    import asyncio
    broker=MockBroker()
    broker.now=STAMP-timedelta(minutes=2)
    source=replace(SOURCE,valid_until=STAMP+timedelta(days=1))
    broker.proof=replace(PROOF,authorized_plan=source)
    points=[{"key":key,"name":key,"territory":"10"} for _,key in source.organizations]
    route={**PLAN,"restaurants":[p["key"] for p in points]}
    assert runtime_store.begin(source,broker.proof,clock=broker.clock).status=="disabled"
    monkeypatch.setenv(READ_FLAG,"1")

    async def read():
        step=runtime_store.begin(source,broker.proof,clock=broker.clock)
        for _ in range(4):
            step=await runtime_store.tick(step.state,resolve_proof=broker.resolve,
                 check_account=broker.check_account,record_account_hold=broker.hold,
                 claim=broker.claim,finish=broker.finish,transport=broker.transport,clock=broker.clock)
            broker.now+=timedelta(seconds=30)
        assert step.status=="snapshot_ready"
        snapshot=step.state.snapshot
        return snapshot,tuple(proof(snapshot,s) for s in SCOPES)

    # Silent baseline before scheduled slot. Following read removes one exact stop.
    first,p1=asyncio.run(read())
    assert len(broker.calls)==4
    before=first.observed_at  # 14:31 Moscow
    assert runtime_store.publish(GRANT,ROUTE,route,points,source,first,p1,LABELS,before)==()
    broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][0]["items"][0]["items"]=[]
    second,p2=asyncio.run(read())
    assert len(broker.calls)==8
    now=second.observed_at
    ids=runtime_store.publish(GRANT,ROUTE,route,points,source,second,p2,LABELS,now)
    assert len(ids)==2
    assert runtime_store.publish(GRANT,ROUTE,route,points,source,second,p2,LABELS,now)==()
    actual=rows(runtime_store.store)
    assert len(actual)==2 and any("Снято со стопа" in r[4] for r in actual)
    assert any("Стоп-листы" in r[4] for r in actual)
    sender=ScriptedMockSender([MockOutcome("accepted",RECEIPT)])
    assert runtime_store.dispatch_tick(GRANT,sender,now)=="disabled"
    assert not sender.calls
    monkeypatch.setenv(DISPATCH_FLAG,"1")
    assert runtime_store.dispatch_tick(GRANT,sender,now)=="sent"
    assert len(sender.calls)==1
    # Authority changes may not reset generations or route.
    with pytest.raises(OutboxError,match="authority_changed"):
        runtime_store.publish(GRANT,ROUTE,{**route,"monitor":False},points,source,second,p2,LABELS,now)


def test_runtime_atomic_rollback_and_unqualified_hold(runtime_store,monkeypatch):
    from dataclasses import replace
    from tests.test_iiko_stoplists_adapter import MockBroker, PLAN as SOURCE, PROOF, proof, LABELS, SCOPES, Method
    from utils.stoplists_runtime_fixture import READ_FLAG
    import asyncio
    broker=MockBroker()
    broker.now=STAMP-timedelta(minutes=4)
    source=replace(SOURCE,valid_until=STAMP+timedelta(days=1))
    broker.proof=replace(PROOF,authorized_plan=source)
    points=[{"key":key,"name":key,"territory":"10"} for _,key in source.organizations]
    route={**PLAN,"restaurants":[p["key"] for p in points],"report":False}
    monkeypatch.setenv(READ_FLAG,"1")
    async def read():
        step=runtime_store.begin(source,broker.proof,clock=broker.clock)
        for _ in range(4):
            step=await runtime_store.tick(step.state,resolve_proof=broker.resolve,
                 check_account=broker.check_account,record_account_hold=broker.hold,
                 claim=broker.claim,finish=broker.finish,transport=broker.transport,clock=broker.clock)
            broker.now+=timedelta(seconds=30)
        assert step.status=="snapshot_ready"
        snap=step.state.snapshot
        return snap,tuple(proof(snap,s) for s in SCOPES)
    first,proofs=asyncio.run(read())
    assert runtime_store.publish(GRANT,ROUTE,route,points,source,first,(),LABELS,first.observed_at)==()
    assert runtime_store.publish(GRANT,ROUTE,route,points,source,first,proofs,LABELS,first.observed_at)==()
    broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][0]["items"][0]["items"]=[]
    second,proofs=asyncio.run(read())
    with runtime_store.store.transaction() as cur:
        cur.execute("""CREATE FUNCTION public.fixture_fail_runtime() RETURNS trigger LANGUAGE plpgsql
             AS $$ BEGIN RAISE EXCEPTION 'fixture rollback'; END $$;
             CREATE TRIGGER fixture_fail_runtime BEFORE UPDATE ON public.stoplists_runtime_fixture_state
             FOR EACH ROW EXECUTE FUNCTION public.fixture_fail_runtime()""")
    try:
        with pytest.raises(psycopg2.Error):
            runtime_store.publish(GRANT,ROUTE,route,points,source,second,proofs,LABELS,second.observed_at)
        assert rows(runtime_store.store)==[]
    finally:
        with runtime_store.store.transaction() as cur:
            cur.execute("DROP TRIGGER fixture_fail_runtime ON public.stoplists_runtime_fixture_state; DROP FUNCTION public.fixture_fail_runtime()")
    assert len(runtime_store.publish(GRANT,ROUTE,route,points,source,second,proofs,LABELS,second.observed_at))==1
