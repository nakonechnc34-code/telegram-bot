"""Desktop seasonal rollout is opt-in and does not change mobile or portal ACLs."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_desktop_holiday as desktop, portal_pilot as portal


def test_desktop_window_validates_exact_window_and_reversible_rollout(monkeypatch):
    enable = "WOKKER_DESKTOP_VITRINE_ENABLED"
    end = "WOKKER_DESKTOP_VITRINE_END_UTC"
    start = desktop.WEB_START
    monkeypatch.delenv(enable, raising=False)
    monkeypatch.delenv(end, raising=False)
    monkeypatch.setenv("WOKKER_MOBILE_VITRINE_ENABLED", "1")
    assert desktop.desktop_holiday_window(start) is None
    monkeypatch.setenv(enable, "1")
    assert desktop.desktop_holiday_window(start - 1) == (start, None)
    for invalid in ("2026-12-19T18:55:00Z", "2027-02-31T21:00:00Z", "2027-01-15T21:00:00+00:00"):
        monkeypatch.setenv(end, invalid)
        assert desktop.desktop_holiday_window(start) is None
    cutoff = start + 60_000
    monkeypatch.setenv(end, "2026-12-19T18:56:00Z")
    assert desktop.desktop_holiday_window(cutoff - 1) == (start, cutoff)
    assert desktop.desktop_holiday_window(cutoff) is None
    monkeypatch.setenv(enable, "0")
    assert desktop.desktop_holiday_window(start) is None


def test_primary_markup_csp_and_separate_mobile_flag(monkeypatch):
    monkeypatch.setattr(portal, "primary_enabled", lambda req: req.host == "wokkeruser.ru")
    monkeypatch.setattr(desktop.time, "time_ns", lambda: desktop.WEB_START * 1_000_000)
    monkeypatch.delenv("WOKKER_DESKTOP_VITRINE_ENABLED", raising=False)
    monkeypatch.delenv("WOKKER_DESKTOP_VITRINE_END_UTC", raising=False)
    monkeypatch.delenv("WOKKER_MOBILE_VITRINE_ENABLED", raising=False)
    app = web.Application()

    async def entry(request):
        return portal.primary_portal_page(request) or web.Response(status=404)

    app.router.add_get("/", entry)

    async def probe():
        async with TestClient(TestServer(app)) as client:
            host = {"Host": "wokkeruser.ru"}
            off = await client.get("/", headers=host)
            assert off.status == 200 and "img-src" not in off.headers["Content-Security-Policy"]
            assert "portal-desktop-holiday-v1.css" not in await off.text()
            monkeypatch.setenv("WOKKER_DESKTOP_VITRINE_ENABLED", "1")
            on = await client.get("/", headers=host)
            assert "img-src 'self'" in on.headers["Content-Security-Policy"]
            assert "'unsafe-inline'" not in on.headers["Content-Security-Policy"]
            assert on.headers["Cache-Control"] == "no-store"
            assert "portal-desktop-holiday-v1.css" in await on.text()
            mobile = await client.get("/", headers={**host, "Sec-CH-UA-Mobile": "?1"}, allow_redirects=False)
            assert mobile.status == 303 and mobile.headers["Location"] == "/mobile"
            assert "portal-desktop-holiday-v1.css" not in await mobile.text()
            assert (await client.get("/", headers={"Host": "other.invalid"})).status == 404

    asyncio.run(probe())
