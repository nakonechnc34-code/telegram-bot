"""Real disposable PostgreSQL process and persisted-plan contract, mock-only."""
from datetime import timedelta
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
import os
import subprocess
import sys
import select

import pytest
from psycopg2.extras import Json

from tests.test_stoplists_multi_route_fixture import lab,store,read,enable,route_set
from tests.test_stoplists_outbox_fixture import STAMP,RECEIPT
from tests.test_iiko_stoplists_adapter import PLAN as SOURCE,Method,LABELS,SCOPES
from utils.stoplists_outbox_fixture import FLAG,FixtureStore,OutboxError,ScriptedMockSender,MockOutcome
from utils.stoplists_runtime_fixture import DISPATCH_FLAG
from utils import stoplists_worker_fence_fixture as runtime

DSN=os.getenv("STOPLIST_OUTBOX_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv(FLAG)!="1",reason="explicit disposable stop-list PG only")


@pytest.fixture
def worker_lab(lab,monkeypatch):
    multi,source,routes,points,broker=lab
    enable(monkeypatch)
    monkeypatch.setenv(DISPATCH_FLAG,"1")
    monkeypatch.setenv(runtime.MODE,"1")
    epoch=str(uuid4())
    with multi.store.transaction() as cur:
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/stoplists-worker-fence-fixture-only.sql").read_text())
        cur.execute("INSERT INTO public.stoplists_multi_fixture_worker_control VALUES(true,1,11,%s,true)",(epoch,))
        for route in routes:
            cur.execute("INSERT INTO public.stoplists_multi_fixture_worker_plans VALUES(%s,11,%s,%s,%s)",
                        (route.route_id,route.revision,Json(route.plan),route.valid_until))
    try:
        yield multi,source,routes,points,broker,epoch
    finally:
        with multi.store.transaction() as cur:
            cur.execute("DROP TABLE public.stoplists_multi_fixture_worker_plans,public.stoplists_multi_fixture_worker_control")


def child():
    db=FixtureStore(DSN)
    with runtime.admission(db,11,os.environ["STOPLIST_TEST_EPOCH"]):
        assert len(runtime.load_routes(db))==2
        print("held",flush=True)
        sys.stdin.read()
    return 0


def test_persisted_worker_exclusive_poll_daily_scope_and_receipt(worker_lab):
    multi,source,routes,points,broker,epoch=worker_lab
    db=multi.store
    with pytest.raises(OutboxError,match="worker_fence_lost"):
        multi.claim_poll(routes,points,source,broker.now)
    proc=subprocess.Popen([sys.executable,"-m","tests.test_stoplists_persisted_worker_pg"],
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
        env={**os.environ,"STOPLIST_TEST_EPOCH":epoch})
    try:
        assert select.select([proc.stdout],[],[],20)[0]
        assert proc.stdout.readline().strip()=="held"
        with pytest.raises(OutboxError,match="worker_busy"):
            with runtime.admission(db,11,epoch):pass
    finally:
        proc.kill();proc.communicate(timeout=10)
    with runtime.admission(db,11,epoch):
        approved=runtime.load_routes(db)
        assert approved==routes
        first=multi.claim_poll(approved,points,source,broker.now)
        assert first
        baseline,proofs=read(broker,source)
        now=baseline.snapshot.observed_at
        with pytest.raises(OutboxError,match="claim_scope_mismatch"):
            multi.publish(approved,points,source,baseline,proofs,LABELS,now)
        assert multi.publish(approved,points,source,baseline,proofs,LABELS,now,poll_claim=first)==()
        assert multi.finish_poll(first,source,now)
        assert multi.claim_poll(approved,points,source,now+timedelta(minutes=4,seconds=59)) is None
        # A persisted plan revision/recipient change cannot bypass grant digest.
        with db.transaction() as cur:
            cur.execute("UPDATE public.stoplists_multi_fixture_worker_plans SET revision=revision+1 WHERE id=%s",(routes[0].route_id,))
        with pytest.raises(OutboxError,match="worker_plan_changed"):
            multi.claim_poll(approved,points,source,now+timedelta(minutes=5))
        with pytest.raises(OutboxError,match="authority_changed"):
            multi.claim_poll(runtime.load_routes(db),points,source,now+timedelta(minutes=5))
        with db.transaction() as cur:
            cur.execute("UPDATE public.stoplists_multi_fixture_worker_plans SET revision=revision-1 WHERE id=%s",(routes[0].route_id,))
        broker.now=now+timedelta(minutes=5)
        second=multi.claim_poll(runtime.load_routes(db),points,source,broker.now)
        assert second
        for i in (0,9):
            broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][i]["items"][0]["items"]=[]
        changed,proofs=read(broker,source)
        later=changed.snapshot.observed_at
        assert len(broker.calls)==8
        # First group's removal has no independent freshness proof; never
        # manufacture a restaurant removal, while other terminal is confirmed.
        proofs=tuple(p for i,p in enumerate(proofs) if i!=0)
        ids=multi.publish(approved,points,source,changed,proofs,LABELS,later,poll_claim=second)
        assert len(ids)==3
        assert multi.publish(approved,points,source,changed,proofs,LABELS,later,poll_claim=second)==()
        assert multi.finish_poll(second,source,later)
        with pytest.raises(OutboxError,match="claim_expired"):
            multi.publish(approved,points,source,changed,proofs,LABELS,later,poll_claim=second)
        with db.transaction() as cur:
            cur.execute("SELECT kind,topic,body FROM public.stoplists_outbox_draft ORDER BY topic,kind")
            result=cur.fetchall()
            assert [(kind,topic) for kind,topic,_ in result]==[("summary","42"),("event","43"),("summary","43")]
            assert "Свежесть не подтверждена" in result[0][2]
            assert "Снято со стопа" in result[1][2]
            cur.execute("SELECT count(*),count(DISTINCT group_id) FROM public.stoplists_multi_fixture_state")
            assert cur.fetchone()==(18,18)
        sender=ScriptedMockSender([MockOutcome("accepted",RECEIPT)])
        assert multi.dispatch_tick(approved,points,source,routes[0].route_id,sender,later)=="sent"
        assert len(sender.calls)==1
        unknown=ScriptedMockSender(["raise"])
        assert multi.dispatch_tick(approved,points,source,routes[1].route_id,unknown,later)=="uncertain"
        assert len(unknown.calls)==1
        # Durable epoch revocation while old process is alive; no new cycle.
        next_epoch=str(uuid4())
        with db.transaction() as cur:
            cur.execute("UPDATE public.stoplists_multi_fixture_worker_control SET epoch=%s",(next_epoch,))
        with pytest.raises(OutboxError,match="worker_fence_lost"):
            multi.dispatch_tick(approved,points,source,routes[1].route_id,sender,later)
    with runtime.admission(db,11,next_epoch):
        approved=runtime.load_routes(db)
        post=ScriptedMockSender([MockOutcome("accepted","mock:"+"b"*32)])
        assert multi.dispatch_tick(approved,points,source,routes[0].route_id,post,later)=="empty"
        assert multi.dispatch_tick(approved,points,source,routes[1].route_id,post,later)=="sent"
        assert multi.dispatch_tick(approved,points,source,routes[1].route_id,post,later)=="empty"
        assert len(post.calls)==1
        with db.transaction() as cur:
            cur.execute("SELECT state,attempts,receipt FROM public.stoplists_outbox_draft ORDER BY state,receipt")
            result=cur.fetchall()
            assert result==[("sent",1,RECEIPT),("sent",1,"mock:"+"b"*32),("uncertain",1,None)]
        # Expired durable poll waits full fresh interval; a stale token cannot
        # finish or publish after a replacement session.
        lost=multi.claim_poll(approved,points,source,later+timedelta(minutes=5))
        assert lost
        assert multi.claim_poll(approved,points,source,later+timedelta(minutes=15)) is None
        assert not multi.finish_poll(lost,source,later+timedelta(minutes=15))
        assert multi.claim_poll(approved,points,source,later+timedelta(minutes=19)) is None
        assert multi.claim_poll(approved,points,source,later+timedelta(minutes=20))


def test_same_point_two_terminal_groups_never_false_removal(worker_lab):
    from utils.iiko_stoplists_source import Scope
    from utils.stoplists_multi_route_fixture import source_authority
    from tests.test_iiko_stoplists_adapter import group_response,alive_response,stops_response,proof,ITEM
    multi,source,routes,points,broker,epoch=worker_lab
    db=multi.store
    extra=Scope(SCOPES[0].organization_id,str(uuid4()))
    scopes=(*SCOPES,extra)
    source=replace(source,expected_scopes=scopes)
    broker.proof=replace(broker.proof,authorized_plan=source)
    broker.responses[Method.GROUPS]=group_response(scopes)
    broker.responses[Method.ALIVE]=alive_response(scopes)
    broker.responses[Method.STOP_LISTS]=stops_response(scopes)
    labels={**LABELS,(extra,ITEM):LABELS[(SCOPES[0],ITEM)]}
    with db.transaction() as cur:
        cur.execute("UPDATE public.stoplists_multi_fixture_source SET authority=%s",(source_authority(source),))
    with runtime.admission(db,11,epoch):
        approved=runtime.load_routes(db)
        claim=multi.claim_poll(approved,points,source,broker.now)
        baseline,proofs=read(broker,source)
        baseline=replace(baseline,expected=len(scopes))
        proofs=(*proofs,proof(baseline.snapshot,extra))
        now=baseline.snapshot.observed_at
        assert multi.publish(approved,points,source,baseline,proofs,labels,now,poll_claim=claim)==()
        assert multi.finish_poll(claim,source,now)
        broker.now=now+timedelta(minutes=5)
        claim=multi.claim_poll(approved,points,source,broker.now)
        broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][0]["items"][0]["items"]=[]
        changed,proofs=read(broker,source)
        changed=replace(changed,expected=len(scopes))
        proofs=(*proofs,proof(changed.snapshot,extra))
        now=changed.snapshot.observed_at
        assert len(multi.publish(approved,points,source,changed,proofs,labels,now,poll_claim=claim))==2
        with db.transaction() as cur:
            cur.execute("SELECT kind,topic,body FROM public.stoplists_outbox_draft ORDER BY topic")
            rows=cur.fetchall()
            assert [(kind,topic) for kind,topic,_ in rows]==[("summary","42"),("summary","43")]
            assert "Снято со стопа" not in rows[0][2]
            assert "mock-0" in rows[0][2] and "Доп" in rows[0][2]
            cur.execute("SELECT count(*) FROM public.stoplists_multi_fixture_state WHERE organization_id=%s",(extra.organization_id,))
            assert cur.fetchone()==(2,)


if __name__=="__main__":
    raise SystemExit(child())
