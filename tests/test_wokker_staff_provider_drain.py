"""Offline provider lifecycle tests: fake transport, no credentials or DB."""
import asyncio
import threading

import pytest

from utils import wokker_staff_provider_drain as drain


def test_default_and_invalid_gate(monkeypatch):
    monkeypatch.delenv(drain.FLAG, raising=False)
    assert drain.readiness_ok() and drain.can_claim(True)
    monkeypatch.setenv(drain.FLAG, "invalid")
    assert not drain.readiness_ok() and not drain.can_claim(True)
    assert drain.can_claim(False)  # unrelated legacy operation unchanged
    async def case():
        async def fake():
            raise AssertionError("invalid mode started provider")
        with pytest.raises(drain.AdmissionClosed):
            await drain.provider_call(True, fake, timeout=.1, terminal=lambda _: True)
    asyncio.run(case())


def test_default_off_preserves_wait_for_cancellation(monkeypatch):
    monkeypatch.setenv(drain.FLAG, "0")
    async def case():
        cancelled = asyncio.Event()
        async def fake():
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()
        with pytest.raises(asyncio.TimeoutError):
            await drain.provider_call(True, fake, timeout=.01, terminal=lambda _: True)
        assert cancelled.is_set()
    asyncio.run(case())


def test_timeout_and_cancel_leave_blocking_provider_tracked():
    async def case():
        ledger = drain.ProviderLedger()
        reached = threading.Event()
        release = threading.Event()
        accepted = []
        def fake():
            reached.set()
            assert release.wait(5)
            accepted.append(True)
            return "accepted"
        try:
            call = asyncio.create_task(ledger.run(lambda: asyncio.to_thread(fake),
                                                   timeout=2, terminal=lambda v: v == "accepted"))
            assert await asyncio.to_thread(reached.wait, 1)
            call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await call
            assert ledger.active_count == 1 and not ledger.ready
            assert not await ledger.drain(timeout=.01)
            with pytest.raises(drain.AdmissionClosed):
                await ledger.run(lambda: asyncio.to_thread(fake), timeout=.02, terminal=bool)
        finally:
            release.set()
        assert await ledger.drain(timeout=2)
        assert accepted == [True]
        assert ledger.active_count == 0 and not ledger.ready and ledger.uncertain
    asyncio.run(case())


def test_timeout_and_unknown_result_are_sticky():
    async def case():
        ledger = drain.ProviderLedger()
        release = asyncio.Event()
        async def fake():
            await release.wait()
            return "accepted"
        try:
            with pytest.raises(asyncio.TimeoutError):
                await ledger.run(fake, timeout=.01, terminal=lambda v: v == "accepted")
            assert ledger.active_count == 1 and ledger.uncertain
        finally:
            release.set()
        assert await ledger.drain(timeout=1)
        assert not ledger.ready
        other = drain.ProviderLedger()
        async def unknown():
            return "unknown"
        assert await other.run(unknown, timeout=.1, terminal=lambda v: v == "accepted") == "unknown"
        assert other.uncertain and not other.ready
    asyncio.run(case())


def test_normal_and_shutdown_admission(monkeypatch):
    monkeypatch.setenv(drain.FLAG, "1")
    ledger = drain.ProviderLedger()
    monkeypatch.setattr(drain, "ledger", ledger)
    async def case():
        async def accepted():
            return "accepted"
        assert drain.readiness_ok() and drain.can_claim(True)
        assert await drain.provider_call(True, accepted, timeout=.1, terminal=lambda v: v == "accepted") == "accepted"
        assert drain.readiness_ok() and ledger.active_count == 0
        drain.uncertain_finish(True)
        assert not drain.readiness_ok() and not drain.can_claim(True)
        await drain.begin_shutdown(None)
        assert ledger.closing and await ledger.drain(timeout=.1)
    asyncio.run(case())


class _FakePool:
    """Only SQL-call ordering, never a substitute for restored PG rehearsal."""
    def __init__(self, row):
        self.row = row
        self.claims = 0
        self.finishes = []
        self.committed = False
        self.fail_finish = False

    def acquire(self, **kwargs):
        from contextlib import asynccontextmanager
        @asynccontextmanager
        async def context():
            yield self
        return context()

    def transaction(self, **kwargs):
        from contextlib import asynccontextmanager
        @asynccontextmanager
        async def context():
            yield
            self.committed = True
        return context()

    async def execute(self, *args, **kwargs):
        pass

    async def fetchrow(self, *args, **kwargs):
        self.claims += 1
        return self.row

    async def fetchval(self, sql, *args, **kwargs):
        if self.fail_finish:
            raise RuntimeError("offline finish loss")
        self.finishes.append(args)
        return args[-1]


@pytest.mark.parametrize("kind", ["news", "schedule"])
def test_actual_fcm_worker_blocks_after_unknown(monkeypatch, kind):
    from types import SimpleNamespace
    from utils.wokker_notification_delivery import ProviderOutcome
    from utils.wokker_notification_news_runtime import run_news_cycle
    from utils.wokker_notification_schedule_runtime import run_schedule_cycle
    monkeypatch.setenv(drain.FLAG, "1")
    ledger = drain.ProviderLedger()
    monkeypatch.setattr(drain, "ledger", ledger)
    async def case():
        pool = _FakePool({"outbox_id": 1, "user_id": 2, "generation": 3,
                          "provider_token": "synthetic-token-000000000"})
        entered = []
        async def sender(_):
            assert pool.committed
            entered.append(True)
            return SimpleNamespace(outcome=ProviderOutcome.UNCERTAIN)
        kwargs = dict(sender=sender, enabled=True, unified=True, staff=True)
        if kind == "news":
            call = run_news_cycle
            kwargs["position_policy"] = True
        else:
            call = run_schedule_cycle
            from datetime import date
            kwargs["first_day"] = date(2026, 12, 29)
        assert await call(pool, **kwargs) == "uncertain"
        assert not ledger.ready and pool.finishes == [(1, 2, 3, "uncertain")]
        assert await call(pool, **kwargs) is None
        assert entered == [True] and pool.claims == 1
    asyncio.run(case())


def test_actual_ios_worker_failed_finish_closes_gate(monkeypatch):
    from utils import ios_news_transport
    from utils.wokker_notification_ios_runtime import run_ios_cycle
    monkeypatch.setenv(drain.FLAG, "1")
    ledger = drain.ProviderLedger()
    monkeypatch.setattr(drain, "ledger", ledger)
    pool = _FakePool({"endpoint":"synthetic", "p256dh":"synthetic", "auth":"synthetic",
                      "handle":"synthetic"})
    pool.fail_finish = True
    entered = []
    class Transport:
        def clear(self): pass
    def send_once(*args, **kwargs):
        assert pool.committed
        entered.append(True)
        return ios_news_transport.Outcome.ACCEPTED
    monkeypatch.setattr(ios_news_transport, "build_vapid", lambda *args: object())
    monkeypatch.setattr(ios_news_transport, "send_once", send_once)
    env = {"WOKKER_NOTIFICATION_AUDIENCE": "staff", "WOKKER_NOTIFICATION_UNIFIED":"1",
           "WOKKER_IOS_NEWS_ENROLLMENT": "1", "WOKKER_IOS_NEWS_SENDER":"1",
           "WOKKER_NOTIFICATION_OUTBOX_NEWS":"1", "WOKKER_IOS_NEWS_PRIVATE_PEM":"synthetic"}
    async def case():
        with pytest.raises(RuntimeError, match="offline finish loss"):
            await run_ios_cycle(pool, "news", env, transport_factory=Transport)
        assert not ledger.ready and ledger.active_count == 0
        assert await run_ios_cycle(pool, "news", env, transport_factory=Transport) is None
        assert entered == [True] and pool.claims == 1
    asyncio.run(case())


def test_smtp_opt_in_cancelled_thread_never_reopens_admission(monkeypatch):
    monkeypatch.setenv(drain.SMTP_FLAG,"1")
    monkeypatch.setenv(drain.FLAG,"0")
    ledger=drain.ProviderLedger()
    monkeypatch.setattr(drain,"ledger",ledger)
    async def case():
        started,release=threading.Event(),threading.Event()
        reached=[]
        def fake():
            started.set()
            assert release.wait(5)
            reached.append(True)
            return "sent",None
        job=asyncio.create_task(drain.smtp_call(lambda:asyncio.to_thread(fake)))
        try:
            assert await asyncio.to_thread(started.wait,1)
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job
            assert not drain.smtp_can_claim() and not drain.readiness_ok()
            assert not await ledger.drain(timeout=.01)
            with pytest.raises(drain.AdmissionClosed):
                await drain.smtp_call(lambda:asyncio.to_thread(fake))
        finally:
            release.set()
        assert await ledger.drain(timeout=2)
        assert reached==[True] and not drain.readiness_ok()
    asyncio.run(case())


def test_smtp_off_keeps_explicit_retry_and_unknown_is_sticky_when_on(monkeypatch):
    monkeypatch.setenv(drain.SMTP_FLAG,"0")
    ledger=drain.ProviderLedger()
    monkeypatch.setattr(drain,"ledger",ledger)
    async def case():
        async def retry():
            return "retry","smtp_rejected"
        async def unknown():
            return "unknown","smtp_acceptance_unknown"
        assert await drain.smtp_call(retry)==("retry","smtp_rejected")
        assert ledger.ready
        monkeypatch.setenv(drain.SMTP_FLAG,"1")
        assert await drain.smtp_call(retry)==("retry","smtp_rejected")
        assert ledger.ready
        assert await drain.smtp_call(unknown)==("unknown","smtp_acceptance_unknown")
        assert not drain.readiness_ok() and not drain.smtp_can_claim()
    asyncio.run(case())



def test_actual_control_email_unknown_blocks_second_claim(monkeypatch):
    import os
    if not os.getenv('DATABASE_URL'):
        monkeypatch.setenv('DATABASE_URL','postgresql://offline:offline@127.0.0.1:1/offline')
    if not os.getenv('ADMIN_PASSWORD'):
        monkeypatch.setenv('ADMIN_PASSWORD','synthetic-offline')
    from routes import control_email as mail
    from routes import control_operational_pdf
    from contextlib import asynccontextmanager
    monkeypatch.setenv(drain.SMTP_FLAG,"1")
    monkeypatch.setenv(drain.FLAG,"0")
    ledger=drain.ProviderLedger()
    monkeypatch.setattr(drain,"ledger",ledger)
    class Pool:
        claims=0
        finished=[]
        @asynccontextmanager
        async def acquire(self):
            yield self
        @asynccontextmanager
        async def transaction(self):
            yield
        async def execute(self,sql,*args):
            if "SET status=$2" in sql:
                self.finished.append(args)
        async def fetchrow(self,sql,*args):
            if "WITH candidate" in sql:
                self.claims+=1
                return dict(id=1,check_id=2,report_revision=3,resubmitted=False,
                            recipient="synthetic",attempts=1)
            if "SELECT status FROM" in sql:
                return {"status":"sending"}
            return {"synthetic":True}
        async def fetchval(self,*args):
            return True
    pool=Pool()
    async def report(*args):
        return {"synthetic":True},{}
    seen=[]
    def fake_send(*args):
        seen.append(True)
        return "unknown","smtp_acceptance_unknown"
    monkeypatch.setattr(mail.db,"get_pool",lambda _:pool)
    monkeypatch.setattr(mail,"build_mail_report",report)
    monkeypatch.setattr(control_operational_pdf,"render_operational_pdf",lambda *a: b"fake")
    monkeypatch.setattr(mail,"make_message",lambda *a:object())
    monkeypatch.setattr(mail,"send_mail",fake_send)
    async def case():
        assert await mail.process_one(None,[None]*6)
        assert not ledger.ready and pool.finished[0][1:3]==("unknown","smtp_acceptance_unknown")
        assert not await mail.process_one(None,[None]*6)
        assert pool.claims==1 and seen==[True]
    asyncio.run(case())


@pytest.mark.parametrize("outcome", ["accepted","uncertain","no_row"])
@pytest.mark.parametrize("lane", ["news","schedule"])
def test_fcm_distributed_claim_and_finish_share_transactions(monkeypatch,outcome,lane):
    from types import SimpleNamespace
    from uuid import uuid4
    from utils import wokker_news_provider_gate as gate
    from utils import wokker_schedule_provider_gate as schedule_gate
    from utils.wokker_notification_schedule_runtime import run_schedule_cycle
    from datetime import date
    from utils.wokker_notification_news_runtime import run_news_cycle
    from utils.wokker_notification_delivery import ProviderOutcome
    for key,value in ((drain.FLAG,"1"),(gate.FLAG,"1"),(gate.SCOPE,str(uuid4())),
                      (gate.GENERATION,str(uuid4())),("WOKKER_NOTIFICATION_AUDIENCE","staff"),
                      ("WOKKER_NOTIFICATION_UNIFIED","1"),(schedule_gate.FLAG,"1" if lane=="schedule" else "0")):
        monkeypatch.setenv(key,value)
    ledger=drain.ProviderLedger()
    monkeypatch.setattr(drain,"ledger",ledger)
    class Pool(_FakePool):
        calls=[]
        tx=0
        active=False
        @__import__("contextlib").asynccontextmanager
        async def transaction(self, **kwargs):
            self.tx+=1
            self.active=True
            try:
                yield
            finally:
                self.active=False
        async def fetchval(self,sql,*args,**kwargs):
            assert self.active
            name=("reserve" if sql.startswith(f"SELECT wokker_provider_quiescence_review.{lane}_reserve(")
                  else "permit_finish" if sql.startswith(f"SELECT wokker_provider_quiescence_review.{lane}_finish(")
                  else "delivery_finish" if sql.startswith("SELECT wokker_push_runtime.finish_news(" if lane=="news" else "SELECT wokker_push_schedule.finish_schedule(") else "contract")
            self.calls.append((self.tx,name,args))
            return args[-1] if name=="delivery_finish" else True
        async def fetchrow(self,*args,**kwargs):
            assert self.active
            self.calls.append((self.tx,"claim",()))
            return self.row
    async def case():
        pool=Pool(None if outcome=="no_row" else
                  {"outbox_id":1,"user_id":2,"generation":3,"provider_token":"synthetic-token-000000000"})
        sent=[]
        async def sender(_):
            assert not pool.active and pool.tx==1
            sent.append(True)
            return SimpleNamespace(outcome=ProviderOutcome.ACCEPTED if outcome=="accepted" else ProviderOutcome.UNCERTAIN)
        if lane=="news":
            result=await run_news_cycle(pool,sender=sender,enabled=True,unified=True,staff=True,position_policy=True)
        else:
            result=await run_schedule_cycle(pool,sender=sender,enabled=True,unified=True,staff=True,first_day=date(2026,12,29))
        assert [x[:2] for x in pool.calls[:3]]==[(1,"contract"),(1,"reserve"),(1,"claim")]
        if outcome=="no_row":
            assert result is None and not sent
            assert pool.calls[-1][:2]==(1,"permit_finish") and pool.calls[-1][2][-1]=="terminal"
        else:
            assert sent==[True] and result==outcome
            assert [x[:2] for x in pool.calls[-2:]]==[(2,"delivery_finish"),(2,"permit_finish")]
            assert pool.calls[-1][2][:-1]==pool.calls[1][2]
            assert pool.calls[-1][2][-1]==("terminal" if outcome=="accepted" else "unknown")
            assert ledger.ready==(outcome=="accepted")
    asyncio.run(case())


@pytest.mark.parametrize("outcome", ["accepted","uncertain","no_row"])
def test_ios_distributed_claim_and_finish_share_transactions(monkeypatch,outcome):
    from uuid import uuid4
    from utils import ios_news_transport
    from utils import wokker_news_provider_gate as news_gate
    from utils import wokker_ios_provider_gate as ios_gate
    from utils.wokker_notification_ios_runtime import run_ios_cycle
    for key,value in ((drain.FLAG,"1"),(news_gate.FLAG,"1"),(news_gate.SCOPE,str(uuid4())),
                      (news_gate.GENERATION,str(uuid4())),("WOKKER_NOTIFICATION_AUDIENCE","staff"),
                      ("WOKKER_NOTIFICATION_UNIFIED","1"),(ios_gate.FLAG,"1")):
        monkeypatch.setenv(key,value)
    ledger=drain.ProviderLedger()
    monkeypatch.setattr(drain,"ledger",ledger)
    class Pool(_FakePool):
        calls=[]
        tx=0
        active=False
        @__import__("contextlib").asynccontextmanager
        async def transaction(self, **kwargs):
            self.tx+=1
            self.active=True
            try:
                yield
            finally:
                self.active=False
        async def fetchval(self,sql,*args,**kwargs):
            assert self.active
            name=("reserve" if sql.startswith("SELECT wokker_provider_quiescence_review.ios_reserve(")
                  else "permit_finish" if sql.startswith("SELECT wokker_provider_quiescence_review.ios_finish(")
                  else "delivery_finish" if sql.startswith("SELECT wokker_work.ios_finish(") else "contract")
            self.calls.append((self.tx,name,args))
            return args[-1] if name=="delivery_finish" else True
        async def fetchrow(self,*args,**kwargs):
            assert self.active
            self.calls.append((self.tx,"claim",()))
            return self.row
    pool=Pool(None if outcome=="no_row" else
              {"endpoint":"synthetic","p256dh":"synthetic","auth":"synthetic","handle":"synthetic"})
    sent=[]
    class Transport:
        def clear(self): pass
    def send_once(*args,**kwargs):
        assert not pool.active and pool.tx==1
        sent.append(True)
        return ios_news_transport.Outcome.ACCEPTED if outcome=="accepted" else object()
    monkeypatch.setattr(ios_news_transport,"send_once",send_once)
    monkeypatch.setattr(ios_news_transport,"build_vapid",lambda *a:object())
    env={"WOKKER_NOTIFICATION_AUDIENCE":"staff","WOKKER_NOTIFICATION_UNIFIED":"1",
         "WOKKER_IOS_NEWS_ENROLLMENT":"1","WOKKER_IOS_NEWS_SENDER":"1",
         "WOKKER_NOTIFICATION_OUTBOX_NEWS":"1","WOKKER_IOS_NEWS_PRIVATE_PEM":"synthetic"}
    async def case():
        result=await run_ios_cycle(pool,"news",env,transport_factory=Transport)
        assert [x[:2] for x in pool.calls[:3]]==[(1,"contract"),(1,"reserve"),(1,"claim")]
        if outcome=="no_row":
            assert result is None and not sent
            assert pool.calls[-1][:2]==(1,"permit_finish") and pool.calls[-1][2][-1]=="terminal"
        else:
            assert sent==[True] and result==outcome
            assert [x[:2] for x in pool.calls[-2:]]==[(2,"delivery_finish"),(2,"permit_finish")]
            assert pool.calls[-1][2][:-1]==pool.calls[1][2]
            assert pool.calls[-1][2][-1]==("terminal" if outcome=="accepted" else "unknown")
            assert ledger.ready==(outcome=="accepted")
    asyncio.run(case())
