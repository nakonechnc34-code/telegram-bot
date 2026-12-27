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


def test_immutable_cache_only_for_exact_public_artwork(monkeypatch):
    import hashlib
    from pathlib import Path
    from routes import portal_pilot as pilot

    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    root = Path(__file__).resolve().parents[1] / "frontend"
    css = (root / "portal-vitrine-v1.css").read_text()
    js = (root / "portal-vitrine-v1.js").read_text()
    app = web.Application()
    pilot.register_portal_pilot(app)

    async def probe():
        async with TestClient(TestServer(app)) as client:
            host = {"Host": "wokkeruser.ru"}
            expected = {"home-fir.png", "home-gifts.png", "tree.webp", "login-fir.png", "login-gifts.png"}
            assert set(pilot._PUBLIC_MOBILE_ART_REVISIONS) == {"/portal-vitrine-v1/" + f for f in expected}
            for filename in expected:
                url = "/portal-vitrine-v1/" + filename
                data = (root / pilot._MOBILE_ASSETS[url][0]).read_bytes()
                # Git's blob id is used only as a public version label, never for authorization.
                git_blob = b"blob " + str(len(data)).encode() + b"\0" + data
                rev = hashlib.sha1(git_blob, usedforsecurity=False).hexdigest()[:16]
                assert f'{url}?v={rev}' in css and f'"{filename}":"{rev}"' in js
                response = await client.get(f"{url}?v={rev}", headers=host)
                assert response.status == 200 and await response.read() == data
                assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"
                for query in ("", "?v=other", f"?v={rev}&extra=1"):
                    r = await client.get(url + query, headers=host)
                    assert "no-store" in r.headers["Cache-Control"]
                r = await client.get(f"{url}?v={rev}", headers={**host, "Authorization": "unused"})
                assert "no-store" in r.headers["Cache-Control"]
                r = await client.get(f"{url}?v={rev}", headers={"Host": "other.invalid"})
                assert r.status == 404 and "no-store" in r.headers["Cache-Control"]
            for url in ("/mobile", "/portal-mobile.js", "/portal-vitrine-v1.css", "/api/portal/mobile/iphone-vitrine",
                        "/api/portal/mobile/workspace"):
                r = await client.get(url + "?v=" + rev, headers=host)
                assert "no-store" in r.headers["Cache-Control"]

    asyncio.run(probe())


def test_winter_first_document_and_bundles(monkeypatch):
    from routes import portal_pilot as pilot

    for flag in ("WOKKER_PORTAL_PILOT", "WOKKER_PORTAL_PRIMARY", "WOKKER_MOBILE_VITRINE_ENABLED",
                 "WOKKER_DESKTOP_VITRINE_ENABLED", "WOKKER_ANDROID_VITRINE_PAUSED"):
        monkeypatch.setenv(flag, "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f"*32)
    monkeypatch.delenv("WOKKER_DESKTOP_VITRINE_END_UTC", raising=False)
    monkeypatch.setattr(holiday.time, "time_ns", lambda: holiday.WEB_START*1_000_000)
    app = web.Application()

    async def root(request):
        return pilot.primary_portal_page(request)

    app.router.add_get("/", root)
    pilot.register_portal_pilot(app)

    async def probe():
        async with TestClient(TestServer(app)) as client:
            host = {"Host":"wokkeruser.ru"}
            for ua, theme, scene, base in (
                    ("iPhone", "portal-vitrine-v1", 'data-vitrine="login"', "portal-mobile.css"),
                    ("Desktop", "portal-desktop-holiday-v1", "desktop-holiday-foreground", "portal-pilot.css")):
                res = await client.get("/", headers={**host,"User-Agent":ua})
                assert res.url.path == ("/mobile" if ua == "iPhone" else "/")
                html = await res.text()
                assert "no-store" in res.headers["Cache-Control"]
                assert "unsafe-inline" not in res.headers["Content-Security-Policy"]
                assert scene in html and html.count('class="scene-tree"') == 1
                assert html.count('class="scene-light"') == 28
                assert html.count('href="#winter-smile"') == 3
                assert html.count('rel="stylesheet"') == 1
                assert html.count('rel="preload"') == 2 and "home-fir.png" not in html
                path = f"/{theme}.css?bundle=1"
                assert path in html
                css = await (await client.get(path, headers=host)).read()
                assert css.startswith((pilot._DIRECTORY/base).read_bytes())
                assert b"--phase:" in css and b"prefers-reduced-motion" in css
            for ua in ("Android Mobile", "Android Mobile; wv"):
                res = await client.get("/", headers={**host,"User-Agent":ua})
                assert res.url.path == "/mobile" and 'class="scene-tree"' not in await res.text()
            monkeypatch.delenv("WOKKER_MOBILE_VITRINE_ENABLED")
            off = await client.get("/mobile", headers={**host,"User-Agent":"iPhone"})
            assert "portal-vitrine-v1" not in await off.text()

    asyncio.run(probe())
