"""Only disposable PG and loopback transport fixtures; no real iiko calls."""
import asyncio
from contextlib import contextmanager
from datetime import date
from pathlib import Path
import os
import subprocess
import sys
from threading import Event
from uuid import uuid4

import pytest
from aiohttp import web, ClientSession

from scripts import check_iiko_sales_access as access
from tests.test_sales_iiko_async_guard_postgres import fixture_db, pool_for, state, until
from tests.test_sales_iiko_read_guard_postgres import isolated_guard, actual_preview_fixture
from utils import iiko_account_hold as account
from utils import iiko_rating_cash_check as rating
from utils import iiko_sales as sales
from utils import iiko_roster_pilot as roster
from utils import iiko_serial_transport_gate as serial
from utils.sales_iiko_async_guard import SerialAsyncGuard

FLAG="WOKKER_IIKO_SERIAL_ADMISSION_ENABLED"


def configure(monkeypatch,scope,tx):
    monkeypatch.setenv(FLAG,"1")
    monkeypatch.setenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED","1")
    monkeypatch.setenv("WOKKER_IIKO_ACCOUNT_HOLD_SCOPE",str(scope))
    def check(value):
        assert value==scope
        with tx() as cur:
            seconds=account.pending(cur,value)
        if seconds:
            raise account.AccountPaused(seconds)
    def report(value,retry):
        assert value==scope
        with tx() as cur:
            account.record(cur,value,retry)
    # Existing shared account semantics against disposable schema, not db pool
    # configured through application or provider environment.
    monkeypatch.setattr(account,"check",check)
    monkeypatch.setattr(account,"report",report)


@pytest.mark.parametrize("scenario",["valid","truncated","mismatch","throttle"])
def test_only_exact_admitted_parser_can_use_sync_transport(isolated_guard,monkeypatch,scenario):
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    async def run():
        async with await pool_for(schema) as pool:
            a=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            with actual_preview_fixture(monkeypatch,scenario,include_config=True) as (_,requests,reports,cfg):
                configure(monkeypatch,scope,tx)
                name,code,day,opener=cfg
                with pytest.raises(access.ProbeError,match="serial admission"):
                    await asyncio.to_thread(sales.preview_channel_checks,name,code,day,opener=opener)
                assert not requests
                def forbidden():
                    raise AssertionError("generic callbacks forbidden ON")
                assert (await a.execute(token=uuid4(),kind="preview",read=forbidden,timeout=10)).status=="unavailable"
                assert (await a.execute_preview(token=token,name=name,code=code,day=day,
                                 opener=opener,timeout=15)).status==("complete" if scenario=="valid" else "uncertain")
                assert len(reports)==(1 if scenario=="throttle" else 3)
                assert len(requests)==3+len(reports)
                assert state(tx,token)==(("terminal","joined") if scenario=="valid" else ("uncertain",None))
                before=list(requests)
                if scenario=="throttle":
                    with tx() as cur:
                        assert account.pending(cur,scope)>0
                repeat=await a.execute_preview(token=token,name=name,code=code,day=day,opener=opener,timeout=15)
                assert repeat.status in {"consumed","paused"}
                assert requests==before
    asyncio.run(run())


def test_cancelled_preview_cannot_start_next_http(isolated_guard,monkeypatch):
    tx,scope,schema=fixture_db(isolated_guard)
    token=uuid4()
    entered,release,returned=Event(),Event(),Event()
    async def run():
        async with await pool_for(schema) as pool:
            a=SerialAsyncGuard(pool,scope=scope,account_scope=scope,owner_instance=uuid4(),enabled=True)
            with actual_preview_fixture(monkeypatch,"valid",include_config=True) as (_,requests,reports,cfg):
                configure(monkeypatch,scope,tx)
                name,code,day,opener=cfg
                class Hold:
                    @contextmanager
                    def open(self,request,timeout):
                        with opener.open(request,timeout=timeout) as response:
                            entered.set()
                            release.wait(5)
                            yield response
                        returned.set()
                task=asyncio.create_task(a.execute_preview(token=token,name=name,code=code,day=day,
                                                           opener=Hold(),timeout=15))
                try:
                    await until(entered.is_set)
                    assert state(tx,token)==("active",None)
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                    await until(lambda:not a._tasks)
                    assert state(tx,token)==("uncertain",None)
                finally:
                    release.set()
                await until(returned.is_set)
                # The worker may finish its first response but cannot call tree.
                await asyncio.sleep(.1)
                assert len(requests)==1 and not reports
                assert (await a.execute_preview(token=uuid4(),name=name,code=code,day=day,
                                                 opener=opener,timeout=15)).status=="uncertain"
    asyncio.run(run())


def test_on_unbound_rating_history_resync_and_metadata_fail_before_http(monkeypatch):
    monkeypatch.setenv(FLAG,"1")
    class Forbidden:
        def open(self,*args,**kwargs):
            raise AssertionError("unadmitted transport invoked")
    opener=Forbidden()
    @contextmanager
    def session():
        yield opener
    monkeypatch.setattr(access,"manual_session",session)
    monkeypatch.setattr(access,"credentials",lambda **kwargs:{})
    day=date(2026,12,26)
    card=sales.RestaurantCard("key","Test","01")
    async def run():
        # This is the exact provider function used by both history and resync,
        # not a substituted fetch. Both their to_thread paths share it.
        for flags in ({},{"with_metrics":True,"with_channel_checks":True,"stop_on_throttle":True}):
            with pytest.raises(access.ProbeError,match="serial admission"):
                await asyncio.to_thread(sales.fetch_card_sales_range,card,day,day,opener=opener,**flags)
        with pytest.raises(access.ProbeError,match="serial admission"):
            await asyncio.to_thread(rating.check_categories,"Test","01",day,{"a":{"p"}},{"cash":"Зал"})
        with pytest.raises(access.ProbeError,match="serial admission"):
            await asyncio.to_thread(access.iiko_request,opener,0,{})
        with pytest.raises(access.ProbeError,match="serial admission"):
            await asyncio.to_thread(access._public_transport_result,opener)
    asyncio.run(run())


def test_standalone_isolated_cli_missing_admission_module_denied(monkeypatch):
    # -I drops repository root from import search; even if module unavailable
    # an explicitly ON standalone script must fail closed instead of HTTP.
    path=Path(__file__).resolve().parents[1]/"scripts/check_iiko_sales_access.py"
    env={k:os.environ[k] for k in ("PATH","HOME","LANG") if k in os.environ}
    env[FLAG]="1"
    code="""import runpy,sys
ns=runpy.run_path(sys.argv[1])
class Forbidden:
    def open(self,*a,**kw): raise AssertionError('unexpected HTTP')
try: ns['iiko_request'](Forbidden(),0,{})
except ns['ProbeError']: print('denied')
else: raise AssertionError('admission bypass')
"""
    assert subprocess.check_output([sys.executable,"-I","-c",code,str(path)],env=env,text=True,timeout=5).strip()=="denied"


def test_native_aiohttp_off_legacy_and_on_no_bypass(monkeypatch):
    async def run():
        calls=[]
        async def handler(request):
            calls.append(1)
            if len(calls)==2:
                return web.json_response({},status=429,headers={"Retry-After":"60"})
            return web.json_response({"token":"synthetic"})
        app=web.Application()
        app.router.add_post(roster._TOKEN_PATH,handler)
        runner=web.AppRunner(app)
        await runner.setup()
        site=web.TCPSite(runner,"127.0.0.1",0)
        await site.start()
        try:
            port=site._server.sockets[0].getsockname()[1]
            monkeypatch.setattr(roster,"_BASE",f"http://127.0.0.1:{port}")
            monkeypatch.delenv(FLAG,raising=False)
            monkeypatch.delenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED",raising=False)
            async with ClientSession(trust_env=False) as session:
                assert await roster._json_post(session,roster._TOKEN_PATH,{})=={"token":"synthetic"}
                with pytest.raises(roster.RosterLimited):
                    await roster._json_post(session,roster._TOKEN_PATH,{})
                for value in ("1","malformed"):
                    monkeypatch.setenv(FLAG,value)
                    with pytest.raises(serial.AdmissionDenied):
                        await roster._json_post(session,roster._TOKEN_PATH,{})
                assert calls==[1,1]
        finally:
            await runner.cleanup()
    asyncio.run(run())
