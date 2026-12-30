"""Real registered HTTP handlers. Paired, bounded, authenticated loopback load only."""
import asyncio
import json
import logging
import math
import os
from pathlib import Path
import secrets
from statistics import median
import time

import asyncpg
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from psycopg2.pool import ThreadedConnectionPool

if os.getenv("SALES_LAB") != "1" or os.getuid() != 10003 or os.getenv("DATABASE_URL"):
    raise RuntimeError("fixture refused")
DB = "postgresql://portal_fixture:portal_local_only@/wokker_sales_fence_lab?host=/var/run/postgresql"
os.environ.update(DATABASE_URL=DB, ADMIN_PASSWORD="unused", WOKKER_PORTAL_PRIMARY="1",
                  WOKKER_PORTAL_PILOT="1", WOKKER_PORTAL_SESSION_SECRET=secrets.token_hex(32))

import db
from routes import portal_sales, portal_session as session, sales, portal_original
from utils.sales_overview_bridge import read_overview, CLOCK
from datetime import datetime, timedelta

logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
COOKIES = {(n, mobile): ("m." if mobile else "") + secrets.token_urlsafe(32)
           for mobile in (False, True) for n in range(1, 29)}
DAY = str(datetime.now(CLOCK).date())
BASE = {"period": "1d", "channel": "all"}
BODIES = {
    "desktop": dict(BASE, restaurant_key=None, restaurant_keys=None, date_from=DAY,
                    date_to=DAY, live_turnover="include"),
    "mobile": dict(BASE, mobile_summary=True),
    "pilot": BASE,
}


def headers(i, view):
    return {"Host": session.PORTAL_HOST, "Origin": session.PORTAL_ORIGIN, "Sec-Fetch-Site": "same-origin",
            "Cookie": f"{session.PORTAL_COOKIE_NAME}={COOKIES[i, view == 'mobile']}",
            **({"X-Wokker-Portal": "sales"} if view == "desktop" else {})}


def client(enabled):
    app = web.Application()
    if enabled:
        app[portal_sales.OVERVIEW_READER] = read_overview
    session.register_portal_session_routes(app)
    portal_sales.register_sales(app, Path("frontend"))
    app.add_routes(sales.routes)

    async def desktop(request):
        result = await portal_original.original_document(request, "sales")
        if result is None:
            raise web.HTTPForbidden()
        return result

    app.router.add_get("/sales", desktop)
    return TestClient(TestServer(app))


async def request(c, view, user=1, expected=200, extra=None, overrides=None):
    path = "/api/sales/dashboard" if view == "desktop" else "/api/portal/sales/overview"
    h = {**headers(user, view), **(overrides or {})}
    start = time.perf_counter()
    async with c.post(path, headers=h, json={**BODIES[view], **(extra or {})}) as response:
        raw = await response.read()
        elapsed = (time.perf_counter() - start) * 1000
        assert response.status == expected, (view, user, expected, response.status, raw[:90])
        assert response.headers["Cache-Control"] == "no-store"
        data = json.loads(raw)
        if expected != 200:
            assert set(data) == {"error"}
        return data, elapsed


async def phase(sent, wait):
    Path("/tmp", sent).touch()
    async with asyncio.timeout(90):
        while not Path("/tmp", wait).exists():
            await asyncio.sleep(.2)


async def security(c, conn):
    for view in ("mobile", "desktop"):
        for i, status in ((22, 401), (23, 401), (24, 403), (26, 403), (27, 401)):
            await request(c, view, i, status)
        for h in ({"Origin": "https://other.invalid"}, {"Sec-Fetch-Site": "same-site"},
                  {"Cookie": "", "Authorization": "Bearer " + "x"*43}):
            await request(c, view, expected=401, overrides=h)
        for key in ("closed", "office", "unknown"):
            await request(c, view, expected=403, extra={"restaurant_key": key})
        await request(c, view, 28)
        await conn.execute("DELETE FROM web_sessions WHERE token=$1", digest(28, view == "mobile"))
        await request(c, view, 28, 401)
    await request(c, "mobile", 25)
    await request(c, "desktop", 25, 403)
    await request(c, "mobile", expected=400, extra={"restaurant_keys": ["f01", "f01"]})
    await request(c, "mobile", expected=403, extra={"restaurant_keys": ["f01", "closed"]})
    await request(c, "desktop", 21, 403, {"restaurant_key": "f04"})
    for view, size in (("mobile", 18), ("desktop", 3)):
        report, _ = await request(c, view, 21)
        rows = report["restaurants"] if view == "mobile" else report["data"]["by_restaurant"]
        assert {r["key"] for r in rows} == {f"f{n:02}" for n in range(1, size+1)}
    assert (await conn.fetchval("SELECT max(last_used_at)>min(last_used_at) FROM web_sessions"))
    print("AUTH_OK origin, cookie, roles, expiry, revocation, TU, IDOR")


def digest(i, mobile):
    return session._session_db_key(COOKIES[i, mobile], session._portal_secret())


def stats(values):
    return median(values), sorted(values)[math.ceil(.95 * len(values))-1]


async def measure(before, after, view, expected):
    for count in (1, 5, 10, 20):
        samples = [[], []]
        for arm in (0, 1, 1, 0):
            c = (before, after)[arm]
            for _ in range(20 // count):
                batch = await asyncio.gather(*(request(c, view, i+1) for i in range(count)))
                for data, ms in batch:
                    assert data == expected
                    samples[arm].append(ms)
        a, b = map(stats, samples)
        print("HTTP", view, count, "n=40/arm p50,p95 ms", *(round(x, 2) for x in (*a, *b)),
              "reduction %", *(round(100*(1-y/x), 2) for x, y in zip(a, b)))


async def main():
    db._pool = ThreadedConnectionPool(2, 20, DB)
    db._async_pool = await asyncpg.create_pool(DB, min_size=2, max_size=4)
    conn = await asyncpg.connect(DB)
    await conn.executemany("""INSERT INTO web_sessions VALUES($1,$2,now()-$3*interval '1 day')""",
                           [(digest(i, m), i, 90 if i == 27 else 1) for i, m in COOKIES])
    async with client(False) as before, client(True) as after:
        screens = {}
        for path, view in (("/sales", "desktop"), ("/sales/mobile", "mobile")):
            r = await after.get(path, headers=headers(1, view), allow_redirects=False)
            assert r.status == 200 and ("sales.js" if view == "desktop" else "app.js") in await r.text()
            screens[path] = await r.text()
        for path in ("/api/sales/me", "/api/sales/restaurants"):
            r = await after.post(path, headers=headers(1, "desktop"), json={"directory_only": True})
            screens[path] = await r.json()
        screens["/api/portal/sales/restaurants"] = await (await after.get(
            "/api/portal/sales/restaurants", headers=headers(1, "mobile"))).json()
        reference = {}
        for view in BODIES:
            reference[view], _ = await request(before, view)
            actual, cold = await request(after, view)
            assert actual == reference[view]
            print("COLD", view, round(cold, 2), "ms")
        for view, options in (("mobile", {"restaurant_keys": ["f01", "f07"]}),
                              ("mobile", {"mobile_refresh": True}), ("desktop", {"live_turnover": "only"})):
            assert (await request(before, view, extra=options))[0] == (await request(after, view, extra=options))[0]
        screens["/api/sales/dashboard"] = reference["desktop"]
        screens["/api/portal/sales/overview"] = reference["mobile"]
        Path("/tmp/screens.json").write_text(json.dumps(screens))
        await security(after, conn)
        await phase("ready", "stopped")
        for view in ("mobile", "desktop"):
            await request(after, view, expected=503)
            await request(after, view, 24, 403)
        await request(after, "pilot", extra={"period": "yesterday"})
        for path in ("/api/portal/session", "/api/portal/sales/restaurants"):
            assert (await after.get(path, headers=headers(1, "mobile"))).status == 200
        await phase("checked", "restarted")
        for view in ("desktop", "mobile"):
            actual, cold = await request(after, view)
            assert actual == reference[view]
            print("RESTART", view, round(cold, 2), "ms")
            await measure(before, after, view, actual)
        week={"period":"custom","date_from":str(datetime.now(CLOCK).date()-timedelta(days=7)),
              "date_to":str(datetime.now(CLOCK).date()-timedelta(days=1))}
        wk, _ = await request(before,"mobile",extra=week)
        assert wk["has_data"] and (await request(after,"mobile",extra=week))[0] == wk
        # Same already-authenticated HTTP clients, same immutable input, one real
        # Sales process restart before EVERY paired first read, no payload warmup.
        Path("/tmp/measured").touch()
        for kind in ("mobile","week"):
            samples=[[],[]]
            for i in range(16):
                await phase(f"cold_request_{kind}_{i}",f"cold_ready_{kind}_{i}")
                report,ms=await request(after,"mobile",extra=week if kind=="week" else None)
                assert report == (wk if kind=="week" else reference["mobile"])
                samples[(0,1,1,0)[i%4]].append(ms)
            print("COLD_ABBA_PROCESS_RESTART",kind,"n=8/arm p50,p95(max) ms",
                  *(round(x,2) for arm in samples for x in stats(arm)),flush=True)
        await phase("cold_done","projection_back")
        warm=[[],[]]
        for arm in (0,1,1,0):
            for _ in range(6):
                report,ms=await request((before,after)[arm],"mobile",extra=week)
                assert report==wk
                warm[arm].append(ms)
        print("WARM_WEEK n=12/arm p50,p95(max) ms",*(round(x,2) for arm in warm for x in stats(arm)),flush=True)
        solo={**week,"restaurant_keys":["f01"]}
        old,_=await request(after,"mobile",extra=solo)
        await request(after,"mobile",24,403,solo)
        await request(after,"mobile",28,401,solo)
        await phase("before_edit","revision_changed")
        await request(after,"mobile",expected=503,extra=solo)
        await request(after,"mobile",expected=503)
        changed,_=await request(before,"mobile",extra=solo)
        assert changed!=old and changed["previous_turnover"]==old["previous_turnover"]+77
        await phase("refused_old","rebuilt")
        assert (await request(after,"mobile",extra=solo))[0]==changed
        await phase("result_changed","missing_day")
        await request(after,"mobile",expected=503,extra=solo)
        await phase("history_done","stale")
        for view in ("desktop", "mobile"):
            await request(after, view, expected=503)
        await request(after, "mobile", extra={"restaurant_keys": ["f02"]})
        print("PASS parity, restart, stale HOLD, unrelated scope")
    await conn.close()
    await db._async_pool.close()
    db._pool.closeall()


asyncio.run(main())
