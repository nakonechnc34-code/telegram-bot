"""One shared mock source for all routes; local disposable PG only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
import os
from pathlib import Path

import psycopg2
import pytest

from tests.test_iiko_stoplists_adapter import MockBroker, PLAN as SOURCE, PROOF, proof, LABELS, SCOPES, Method
from tests.test_stoplists_outbox_fixture import STAMP, PLAN, rows, store
from utils.iiko_stoplists_cloud import Batch
from utils.stoplists_multi_route_fixture import MultiRouteScheduler, Route, MULTI_FLAG, source_authority, route_authority
from utils.stoplists_runtime_fixture import READ_FLAG, DISPATCH_FLAG
from utils.stoplists_outbox_fixture import RecipientGrant, ScriptedMockSender, MockOutcome, OutboxError, FLAG

DSN=os.getenv("STOPLIST_OUTBOX_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv(FLAG)!="1",reason="explicit disposable stop-list outbox PG lab only")


def route_set(source,expiry):
    points=[{"key":key,"name":key,"territory":"10"} for _,key in source.organizations]
    routes=[]
    for i,chunk in enumerate((points[:9],points[9:])):
        config={**PLAN,"restaurants":[p["key"] for p in chunk],"topic":str(42+i)}
        routes.append(Route(f"55555555-5555-5555-5555-55555555555{i}",1,config,
            RecipientGrant(config["chat"],config["topic"],True,True),expiry))
    return tuple(routes),points


def provision(store, source, routes, points):
    with store.transaction() as cur:
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/stoplists-multi-route-fixture-only.sql").read_text())
        cur.execute("INSERT INTO public.stoplists_multi_fixture_source VALUES(TRUE,%s)",(source_authority(source),))
        for route in routes:
            cur.execute("INSERT INTO public.stoplists_multi_fixture_routes(route_id,authority,enabled,valid_until) VALUES(%s,%s,TRUE,%s)",
                        (route.route_id,route_authority(route,points),route.valid_until))


def cleanup(store):
    with store.transaction() as cur:
        cur.execute("""DROP TABLE public.stoplists_multi_fixture_bindings,public.stoplists_multi_fixture_state,public.stoplists_multi_fixture_poll,
            public.stoplists_multi_fixture_routes,public.stoplists_multi_fixture_source;
            DROP FUNCTION public.stoplists_multi_fixture_revocation()""")


@pytest.fixture
def lab(store,monkeypatch):
    source=replace(SOURCE,valid_until=STAMP+timedelta(days=2))
    routes,points=route_set(source,STAMP+timedelta(days=1))
    provision(store,source,routes,points)
    broker=MockBroker()
    broker.now=STAMP-timedelta(minutes=2)
    broker.proof=replace(PROOF,authorized_plan=source)
    yield MultiRouteScheduler(store),source,routes,points,broker
    cleanup(store)


def read(broker,source):
    from utils.iiko_stoplists_adapter import start
    async def once():
        step=start(source,broker.proof,enabled=True,clock=broker.clock)
        for _ in range(4):
            step=await broker.step(step.state)
            broker.now+=timedelta(seconds=30)
        assert step.status=="snapshot_ready"
        snapshot=step.state.snapshot
        return Batch("freshness_unverified",len(SCOPES),len(snapshot.terminal_candidates),0,snapshot),tuple(proof(snapshot,s) for s in SCOPES)
    return asyncio.run(once())


def enable(monkeypatch):
    monkeypatch.setenv(MULTI_FLAG,"1")
    monkeypatch.setenv(READ_FLAG,"1")


def publish(lab,batch,proofs,routes=None):
    multi,source,original,points,_=lab
    return multi.publish(original if routes is None else routes,points,source,batch,proofs,LABELS,batch.snapshot.observed_at)


def test_one_batch_two_routes_restart_and_recipient_dedupe(lab,monkeypatch):
    multi,source,routes,points,broker=lab
    batch,p=read(broker,source)
    with pytest.raises(OutboxError,match="multi_fixture_off"):
        publish(lab,batch,p)
    enable(monkeypatch)
    assert publish(lab,batch,())==()
    assert publish(lab,batch,p)==()
    # Both territories change in ONE source read; four provider operations not
    # 18 per restaurant or 4 per route.
    for idx in (0,9):
        broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][idx]["items"][0]["items"]=[]
    changed,proofs=read(broker,source)
    assert len(broker.calls)==8
    ids=publish(lab,changed,proofs)
    assert len(ids)==4 # event + daily aggregate per route
    restarted=MultiRouteScheduler(multi.store)
    assert restarted.publish(routes,points,source,changed,proofs,LABELS,changed.snapshot.observed_at)==()
    with multi.store.transaction() as cur:
        cur.execute("""SELECT b.route_id::text,o.kind,o.topic,o.body FROM public.stoplists_multi_fixture_bindings b
            JOIN public.stoplists_outbox_draft o ON o.id=b.outbox_id ORDER BY o.topic,o.kind""")
        out=cur.fetchall()
        assert [(a,b,c) for a,b,c,_ in out]==[(r.route_id,kind,r.plan["topic"]) for r in routes for kind in ("event","summary")]
        assert all("mock-9" not in body for _,_,topic,body in out if topic=="42")
        cur.execute("SELECT count(*),min(revision) FROM (SELECT (state_json::jsonb->0->>'generation')::int revision FROM public.stoplists_multi_fixture_state) s")
        assert cur.fetchone()==(18,2)


def test_concurrent_publication_and_revocation(lab,monkeypatch):
    multi,source,routes,points,broker=lab
    enable(monkeypatch)
    first,proofs=read(broker,source)
    assert publish(lab,first,proofs)==()
    for idx in (0,9):
        broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][idx]["items"][0]["items"]=[]
    changed,proofs=read(broker,source)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:publish(lab,changed,proofs),range(2)))
    assert sorted(map(len,results))==[0,4]
    with multi.store.transaction() as cur:
        cur.execute("UPDATE public.stoplists_multi_fixture_routes SET enabled=FALSE WHERE route_id=%s",(routes[0].route_id,))
    with pytest.raises(psycopg2.Error):
        with multi.store.transaction() as cur:
            cur.execute("UPDATE public.stoplists_multi_fixture_routes SET enabled=TRUE WHERE route_id=%s",(routes[0].route_id,))
    monkeypatch.setenv(DISPATCH_FLAG,"1")
    sender=ScriptedMockSender([MockOutcome("accepted","mock:"+"a"*32)])
    assert multi.dispatch_tick(routes,points,source,routes[0].route_id,sender,changed.snapshot.observed_at)=="disabled"
    assert not sender.calls
    assert multi.dispatch_tick(routes,points,source,routes[1].route_id,sender,changed.snapshot.observed_at)=="sent"
    assert len(sender.calls)==1 and sender.calls[0].topic=="43"
    assert len([r for r in rows(multi.store) if r[1]=="sent"])==1


def test_authority_scope_and_atomic_fanout_rollback(lab,monkeypatch):
    multi,source,routes,points,broker=lab
    enable(monkeypatch)
    first,proofs=read(broker,source)
    with pytest.raises(OutboxError,match="route_scope_mismatch"):
        publish(lab,first,proofs,routes[:1])
    with pytest.raises(OutboxError,match="authority_changed"):
        publish(lab,first,proofs,(replace(routes[0],revision=2),routes[1]))
    assert publish(lab,first,proofs)==()
    for idx in (0,9):
        broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][idx]["items"][0]["items"]=[]
    changed,proofs=read(broker,source)
    with multi.store.transaction() as cur:
        cur.execute("""CREATE FUNCTION public.fixture_fail_multi() RETURNS trigger LANGUAGE plpgsql
             AS $$ BEGIN IF NEW.topic='43' THEN RAISE EXCEPTION 'fixture rollback'; END IF; RETURN NEW; END $$;
             CREATE TRIGGER fixture_fail_multi BEFORE INSERT ON public.stoplists_outbox_draft
             FOR EACH ROW EXECUTE FUNCTION public.fixture_fail_multi()""")
    try:
        with pytest.raises(psycopg2.Error):
            publish(lab,changed,proofs)
        assert rows(multi.store)==[]
        with multi.store.transaction() as cur:
            cur.execute("SELECT DISTINCT state_json::jsonb->0->>'generation' FROM public.stoplists_multi_fixture_state")
            assert cur.fetchall()==[("1",)]
    finally:
        with multi.store.transaction() as cur:
            cur.execute("DROP TRIGGER fixture_fail_multi ON public.stoplists_outbox_draft; DROP FUNCTION public.fixture_fail_multi()")
    assert len(publish(lab,changed,proofs))==4


def test_missing_freshness_stays_unknown_across_routes(lab,monkeypatch):
    multi,source,routes,points,broker=lab
    enable(monkeypatch)
    broker.now=STAMP
    batch,proofs=read(broker,source)
    # No trusted proof from source batch itself: 18 terminal candidates are not
    # sufficient; only the one independently attested scope may become baseline.
    assert len(publish(lab,batch,proofs[:1]))==2
    with multi.store.transaction() as cur:
        cur.execute("SELECT topic,body FROM public.stoplists_outbox_draft ORDER BY topic")
        summaries=cur.fetchall()
        assert len(summaries)==2
        assert all("Свежесть не подтверждена" in body for _,body in summaries)
        assert all("Без стопов:" not in body for _,body in summaries)
        cur.execute("SELECT count(*) FROM public.stoplists_multi_fixture_state")
        assert cur.fetchone()==(1,)


def test_one_durable_poll_claim_across_all_routes_no_immediate_retry(lab,monkeypatch):
    multi,source,routes,points,_=lab
    assert multi.claim_poll(routes,points,source,STAMP) is None
    enable(monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims=list(pool.map(lambda _:multi.claim_poll(routes,points,source,STAMP),range(2)))
    claim=next(c for c in claims if c is not None)
    assert sum(c is not None for c in claims)==1
    assert multi.finish_poll(claim,source,STAMP+timedelta(seconds=30))
    assert not multi.finish_poll(claim,source,STAMP+timedelta(seconds=40))
    assert multi.claim_poll(routes,points,source,STAMP+timedelta(minutes=5)) is None
    next_claim=multi.claim_poll(routes,points,source,STAMP+timedelta(minutes=6))
    assert next_claim is not None
    # Crash / lost owner: mark expired without immediate repeat.
    assert multi.claim_poll(routes,points,source,STAMP+timedelta(minutes=16)) is None
    assert not multi.finish_poll(next_claim,source,STAMP+timedelta(minutes=16))
    assert multi.claim_poll(routes,points,source,STAMP+timedelta(minutes=20)) is None
    assert multi.claim_poll(routes,points,source,STAMP+timedelta(minutes=21)) is not None


def test_coordinator_one_poll_no_proof_no_write_and_no_immediate_repeat(lab,monkeypatch):
    from utils.stoplists_cycle_fixture import poll_once,Result
    multi,source,routes,points,broker=lab
    calls=[]
    now=[STAMP]
    async def read_once():
        calls.append("read")
        # Existing mock adapter builds a synthetic snapshot observed during the poll.
        from utils.iiko_stoplists_adapter import start
        broker.now=now[0]
        step=start(source,broker.proof,enabled=True,clock=broker.clock)
        for _ in range(4):
            step=await broker.step(step.state)
            broker.now+=timedelta(seconds=30)  # shared mock dictionary bucket pacing
        assert step.status=="snapshot_ready"
        snapshot=step.state.snapshot
        now[0]=broker.now
        return Batch("freshness_unverified",len(SCOPES),len(snapshot.terminal_candidates),0,snapshot)
    async def no_proof(snapshot):
        calls.append("verify")
        return ()
    async def qualified(snapshot):
        calls.append("verify")
        return tuple(proof(snapshot,s) for s in SCOPES)
    def run(verifier):
        return asyncio.run(poll_once(multi,routes,points,source,LABELS,read_batch=read_once,
                                    verify_snapshot=verifier,clock=lambda:now[0]))
    assert run(no_proof)==Result("disabled") and not calls
    enable(monkeypatch)
    assert run(no_proof)==Result("freshness_unverified")
    assert calls==["read","verify"] and len(broker.calls)==4
    assert rows(multi.store)==[]
    with multi.store.transaction() as cur:
        cur.execute("SELECT count(*) FROM public.stoplists_multi_fixture_state")
        assert cur.fetchone()==(0,)
    assert run(qualified)==Result("not_due") and len(calls)==2
    now[0]+=timedelta(minutes=5)
    assert run(qualified).confirmed_groups==18
    with multi.store.transaction() as cur:
        cur.execute("SELECT count(*) FROM public.stoplists_multi_fixture_state")
        assert cur.fetchone()==(18,)
    assert len(broker.calls)==8


def test_coordinator_stale_and_replaced_claim_cannot_publish(lab,monkeypatch):
    from utils.stoplists_cycle_fixture import poll_once,Result
    multi,source,routes,points,broker=lab
    enable(monkeypatch)
    stale,p=read(broker,source)
    calls=[]
    async def old():return stale
    async def verifier(snapshot):
        calls.append(snapshot)
        return p
    now=[stale.snapshot.observed_at+timedelta(seconds=30)]
    result=asyncio.run(poll_once(multi,routes,points,source,LABELS,read_batch=old,
                               verify_snapshot=verifier,clock=lambda:now[0]))
    assert result==Result("snapshot_outside_poll") and not calls
    now[0]+=timedelta(minutes=5)
    claim=multi.claim_poll(routes,points,source,now[0]);assert claim is not None
    broker.now=now[0]
    current,proofs=read(broker,source)
    assert multi.finish_poll(claim,source,broker.now)
    with pytest.raises(OutboxError,match="claim_expired"):
        multi.publish(routes,points,source,current,proofs,LABELS,broker.now,poll_claim=claim)
    assert rows(multi.store)==[]


def test_coordinator_cancelled_source_retains_full_poll_interval(lab,monkeypatch):
    from utils.stoplists_cycle_fixture import poll_once,Result
    multi,source,routes,points,broker=lab
    enable(monkeypatch)
    calls=[]
    async def cancel():
        calls.append("read")
        raise asyncio.CancelledError()
    async def verifier(snapshot):
        calls.append("verify")
        return ()
    def run():
        return asyncio.run(poll_once(multi,routes,points,source,LABELS,read_batch=cancel,
                                    verify_snapshot=verifier,clock=lambda:STAMP))
    with pytest.raises(asyncio.CancelledError):run()
    assert run()==Result("not_due")
    assert calls==["read"] and rows(multi.store)==[]
