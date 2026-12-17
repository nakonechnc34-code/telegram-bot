"""Public decoration gives no credential and has no access to employee data."""
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from routes import portal_holiday as holiday


def test_vitrine_exact_boundary_and_http_default_off(monkeypatch):
    berlin = datetime(2026,12,19,22,0,tzinfo=ZoneInfo("Europe/Berlin"))
    assert holiday.START == int(berlin.timestamp()*1000)
    app=web.Application()
    app.router.add_get("/api/portal/mobile/vitrine",holiday.mobile_vitrine_policy)
    async def probe():
        async with TestClient(TestServer(app)) as client:
            path="/api/portal/mobile/vitrine"
            headers={"Host":"wokkeruser.ru"}
            monkeypatch.delenv("WOKKER_MOBILE_VITRINE_ENABLED",raising=False)
            monkeypatch.setattr(holiday.time,"time_ns",lambda: holiday.START*1000000)
            response=await client.get(path,headers=headers)
            assert response.status==200 and response.headers["Cache-Control"]=="no-store, private"
            assert (await response.json())["enabled"] is False
            assert (await client.get(path,headers={"Host":"other.invalid"})).status==404
            monkeypatch.setenv("WOKKER_MOBILE_VITRINE_ENABLED","1")
            for edge in (-1,0):
                monkeypatch.setattr(holiday.time,"time_ns",lambda: (holiday.START+edge)*1000000)
                data=await (await client.get(path,headers=headers)).json()
                assert data["enabled"] is True
                assert (data["serverNowMs"]>=data["startsAtMs"]) == (edge==0)
                assert set(data)=={"startsAtMs","serverNowMs","validUntilMs","endsAtMs","theme","version","enabled"}
    asyncio.run(probe())
