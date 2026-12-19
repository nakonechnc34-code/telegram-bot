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


def test_iphone_early_lease_keeps_installed_android_contract(monkeypatch):
    assert holiday.START - holiday.WEB_START == 125 * 60 * 1000
    app = web.Application()
    app.router.add_get("/api/portal/mobile/vitrine", holiday.mobile_vitrine_policy)
    app.router.add_get("/api/portal/mobile/iphone-vitrine", holiday.iphone_vitrine_policy)

    async def probe():
        async with TestClient(TestServer(app)) as client:
            host = {"Host": "wokkeruser.ru"}
            native_path = "/api/portal/mobile/vitrine"
            iphone_path = "/api/portal/mobile/iphone-vitrine"
            monkeypatch.setenv("WOKKER_MOBILE_VITRINE_ENABLED", "1")
            for now in (holiday.WEB_START - 1, holiday.WEB_START, holiday.START - 1, holiday.START):
                monkeypatch.setattr(holiday.time, "time_ns", lambda: now * 1_000_000)
                android_response = await client.get(native_path, headers=host)
                iphone_response = await client.get(iphone_path, headers=host)
                for response in (android_response, iphone_response):
                    assert response.status == 200 and response.headers["Cache-Control"] == "no-store, private"
                native = await android_response.json()
                iphone = await iphone_response.json()
                assert native == {
                    "version": 1, "theme": holiday.THEME, "enabled": True,
                    "serverNowMs": now, "startsAtMs": holiday.START, "endsAtMs": None,
                    "validUntilMs": now + 60_000,
                }
                assert iphone == {**native, "startsAtMs": holiday.WEB_START}
                assert (iphone["serverNowMs"] >= iphone["startsAtMs"]) == (now >= holiday.WEB_START)
                assert (native["serverNowMs"] >= native["startsAtMs"]) == (now >= holiday.START)
            monkeypatch.delenv("WOKKER_MOBILE_VITRINE_ENABLED")
            assert (await (await client.get(iphone_path, headers=host)).json())["enabled"] is False
            assert (await client.get(iphone_path, headers={"Host": "other.invalid"})).status == 404

    asyncio.run(probe())
