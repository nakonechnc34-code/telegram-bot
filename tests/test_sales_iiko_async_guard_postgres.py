"""Only disposable PG16/17 and ephemeral local HTTP, never provider."""
import asyncio
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from threading import Event, Thread
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import pytest

from tests.test_sales_iiko_read_guard_postgres import isolated_guard, actual_preview_fixture
from utils import sales_iiko_read_guard as guard
from utils.sales_iiko_async_guard import SerialAsyncGuard, PacedResponse


@contextmanager
def local_http(*, delayed=False, code=200, truncated=False):
    entered, release, completed = Event(), Event(), Event()
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            requests.append(1)
            entered.set()
            if delayed:
                release.wait(5)
            self.send_response(code)
            self.send_header("Content-Length", "4" if truncated else "2")
            if code == 429:
                self.send_header("Retry-After","2400")
            self.end_headers()
            self.wfile.write(b"ok")
            self.wfile.flush()
            completed.set()
    server = ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread = Thread(target=server.serve_forever,daemon=True)
    thread.start()
    def read():
        conn = HTTPConnection("127.0.0.1",server.server_port,timeout=5)
        try:
            conn.request("GET","/")
            response = conn.getresponse()
            body = response.read()  # raises IncompleteRead for partial body
            assert body == b"ok"
            if response.status == 429:
                return PacedResponse(None,"rate_limited",int(response.getheader("Retry-After")))
            assert response.status == 200
            return PacedResponse(body)
        finally:
            conn.close()
    try:
        yield read,entered,release,completed,requests
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join()


def fixture_db(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        cur.execute("UPDATE wokker_sales_iiko_read_scope SET pace_policy_sha=%s WHERE scope=%s",
                    (guard.FAST_ALL_PACE_POLICY,str(scope)))
        cur.execute("SELECT current_schema()")
        schema=cur.fetchone()[0]
    return tx,scope,schema


async def pool_for(schema):
    dsn=os.environ["SALES_TEST_DSN"]
    url=urlsplit(dsn)
    assert url.hostname=="127.0.0.1" and url.path=="/sales_test"
    return await asyncpg.create_pool(dsn,min_size=1,max_size=3,command_timeout=2,
                                    server_settings={"search_path":schema+",pg_catalog"})


async def until(predicate):
    for _ in range(250):
        if predicate():
            return
        await asyncio.sleep(.02)
    raise AssertionError("bounded fixture wait exceeded")


def state(tx,token):
    with tx() as cur:
        cur.execute("SELECT state,terminal_proof FROM wokker_sales_iiko_read_permit WHERE permit_id=%s",
                    (str(token),))
        return cur.fetchone()


def test_async_off_and_scope_mismatch_have_no_db_or_http():
    async def run():
        scope=uuid4()
        def forbidden():
            raise AssertionError("no transport")
        assert (await SerialAsyncGuard(None,scope=scope,account_scope=scope,owner_instance=uuid4())
                .execute(token=uuid4(),kind="preview",read=forbidden,timeout=1)).status=="disabled"
        assert (await SerialAsyncGuard(None,scope=scope,account_scope=uuid4(),owner_instance=uuid4(),enabled=True)
                .execute(token=uuid4(),kind="preview",read=forbidden,timeout=1)).status=="unavailable"
    asyncio.run(run())


@pytest.mark.parametrize("kind",["preview","background"])
def test_async_actual_committed_exclusion_and_join(isolated_guard,kind):
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    async def run():
        async with await pool_for(schema) as pool:
            a=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            b=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            with local_http(delayed=True) as (read,entered,release,completed,requests):
                task=asyncio.create_task(a.execute(token=token,kind=kind,read=read,timeout=10))
                await until(entered.is_set)
                assert state(tx,token)==("active",None)
                assert (await b.execute(token=uuid4(),kind="background",read=read,timeout=10)).status=="busy"
                release.set()
                result=await task
                assert result.status=="complete" and result.value==b"ok"
                assert state(tx,token)==("terminal","joined")
                assert (await a.execute(token=token,kind=kind,read=read,timeout=10)).status=="consumed"
                assert (await b.execute(token=uuid4(),kind="preview",read=read,timeout=10)).status=="paused"
                assert len(requests)==1
    asyncio.run(run())


@pytest.mark.parametrize("mode",["cancel","timeout","truncated"])
def test_async_cancel_timeout_partial_no_late_release(isolated_guard,mode):
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    async def run():
        async with await pool_for(schema) as pool:
            a=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            b=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            with local_http(delayed=mode!="truncated",truncated=mode=="truncated") as (read,entered,release,completed,requests):
                task=asyncio.create_task(a.execute(token=token,kind="preview",read=read,timeout=1.5 if mode=="timeout" else 10))
                await until(entered.is_set)
                if mode=="cancel":
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                    await until(lambda: not a._tasks)
                else:
                    assert (await task).status=="uncertain"
                assert state(tx,token)==("uncertain",None)
                release.set()
                await until(completed.is_set)
                assert (await b.execute(token=uuid4(),kind="background",read=read,timeout=10)).status=="uncertain"
                assert state(tx,token)==("uncertain",None)
                assert len(requests)==1
    asyncio.run(run())


@pytest.mark.parametrize("failure",["lost_grant","lost_finish","429"])
def test_async_ambiguous_commit_and_durable_retry_after(isolated_guard,failure):
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    class LostAck(SerialAsyncGuard):
        async def _transaction(self,operation,*args,**kwargs):
            result=await super()._transaction(operation,*args,**kwargs)
            if ((operation is guard.claim and failure=="lost_grant")
                or (operation is guard.finish_proven and failure=="lost_finish")):
                raise RuntimeError("synthetic acknowledgement lost after actual commit")
            return result
    async def run():
        async with await pool_for(schema) as pool:
            a=LostAck(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            with local_http(code=429 if failure=="429" else 200) as (read,entered,release,completed,requests):
                result=await a.execute(token=token,kind="preview",read=read,timeout=10)
                assert result.status==("complete" if failure=="429" else "uncertain")
                assert len(requests)==(0 if failure=="lost_grant" else 1)
                assert state(tx,token)==(("uncertain",None) if failure=="lost_grant" else ("terminal","joined"))
                b=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
                assert (await b.execute(token=token,kind="preview",read=read,timeout=10)).status in {"consumed","paused"}
                if failure=="429":
                    with tx() as cur:
                        cur.execute("SELECT extract(epoch FROM(not_before-clock_timestamp())) FROM wokker_iiko_account_hold")
                        assert cur.fetchone()[0]>=2390
                assert len(requests)==(0 if failure=="lost_grant" else 1)
    asyncio.run(run())

def test_async_cancel_after_commit_ack_in_flight_never_invokes(isolated_guard):
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    async def run():
        acknowledged, resume = asyncio.Event(), asyncio.Event()
        class DelayedAck(SerialAsyncGuard):
            async def _transaction(self,operation,*args,**kwargs):
                result=await super()._transaction(operation,*args,**kwargs)
                if operation is guard.claim:
                    acknowledged.set()
                    await resume.wait()
                return result
        async with await pool_for(schema) as pool:
            a=DelayedAck(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            b=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            def forbidden():
                raise AssertionError("cancelled caller must never invoke transport")
            task=asyncio.create_task(a.execute(token=token,kind="preview",read=forbidden,timeout=10))
            await asyncio.wait_for(acknowledged.wait(),5)
            assert state(tx,token)==("active",None)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            resume.set()
            await until(lambda: not a._tasks)
            assert state(tx,token)==("uncertain",None)
            assert (await b.execute(token=uuid4(),kind="background",read=forbidden,timeout=10)).status=="uncertain"
    asyncio.run(run())

def test_async_direct_exact_sql_roundtrip(isolated_guard):
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    async def run():
        async with await pool_for(schema) as pool:
            owner=uuid4()
            a=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=owner,enabled=True)
            # Direct bridge regression deliberately surfaces DB/type errors
            # rather than swallowing them as the public fail-closed outcome.
            status,deadline=await a._transaction(guard.claim,scope,token,owner,"preview",
                                          enabled=True,pace_policy=guard.FAST_ALL_PACE_POLICY)
            assert status=="granted" and deadline is not None
            assert await a._transaction(guard.finish_proven,scope,token,owner,proof="joined",
                      pace_policy=guard.FAST_ALL_PACE_POLICY,paced_outcome="success")
            assert state(tx,token)==("terminal","joined")
    asyncio.run(run())

@pytest.mark.parametrize("scenario",["valid","truncated","mismatch","throttle"])
def test_async_existing_sales_parser_transport_admission(isolated_guard,monkeypatch,scenario):
    from utils.sales_iiko_supervised_read import CompleteResponse
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    async def run():
        async with await pool_for(schema) as pool:
            a=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            with actual_preview_fixture(monkeypatch,scenario) as (read,requests,reports):
                def trusted_preview():
                    result=read()
                    return PacedResponse(result.value) if type(result) is CompleteResponse else None
                outcome=await a.execute(token=token,kind="preview",read=trusted_preview,timeout=15)
                if scenario=="valid":
                    assert outcome.status=="complete"
                    assert outcome.value["verified_checks"]==4
                    assert outcome.value["verified_payment_rows"]==3
                    assert state(tx,token)==("terminal","joined")
                else:
                    # Existing parser's 429 path is not a trusted complete
                    # transport marker; we cannot infer a proved settlement.
                    assert outcome.status=="uncertain"
                    assert state(tx,token)==("uncertain",None)
                assert len(reports)==(1 if scenario=="throttle" else 3)
                assert len(requests)==3+len(reports)
                before=list(requests)
                assert (await a.execute(token=token,kind="preview",read=trusted_preview,timeout=15)).status=="consumed"
                assert requests==before
    asyncio.run(run())
