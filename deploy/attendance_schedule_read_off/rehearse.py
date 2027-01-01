"""Executable end-to-end OFF rehearsal. Only local disposable synthetic inputs."""

import asyncio
import json
import os
import sys
import time
from contextlib import AsyncExitStack, closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import psycopg2
from aiohttp import ClientSession, DummyCookieJar
from aiohttp.test_utils import TestServer
from bridge import HOST, ORIGIN, Receipt, isolated
from ci_peer import Worker, channel, connection
from contract import MODULES, PINS, source
from playwright.async_api import async_playwright

SECRET = "0123456789abcdef" * 4
TU, OTHER, DENIED, MOBILE, OWNER = "T" * 43, "B" * 43, "D" * 43, "m." + "M" * 43, "O" * 43
A, B = ("alpha", "Точка А", 11), ("beta", "Точка Б", 12)
TIME, SCHEDULE = "/api/timesheet/", "/api/portal/schedule/"
NEVER = (
    "RLS_CANARY",
    "HIDDEN_GUEST",
    "FORMER_GUEST",
    "RETIRED",
    "NEVER_RETURN",
    "password_hash",
    "тайный гость",
)
TODAY = datetime.now(ZoneInfo("Europe/Moscow")).date()
MONDAY = TODAY - timedelta(days=TODAY.weekday())
WEEK = {"monday": str(MONDAY), "restaurant_key": "alpha", "navigation": True}
MATRIX = {
    "date_from": str(MONDAY),
    "date_to": str(MONDAY + timedelta(days=6)),
    "period": "week",
    "include_edits": True,
}


def denied(*a, **kw):
    raise AssertionError("legacy/provider path")


def portal(channels, state, backend=None):
    import private_employee_launcher as launch

    os.environ.update(
        launch.FLAGS,
        DATABASE_URL="postgresql://nobody@/no_legacy_db?host=/nonexistent-wokker-legacy",
        ADMIN_PASSWORD="unused-sentinel-only-not-an-account",
        WOKKER_PORTAL_SESSION_SECRET=SECRET,
    )
    import db

    db.get_conn = db.get_pool = db.init_pool = db.init_async_pool = denied
    import employee_sales_ui_mount as overlay
    from employee_sales_scope import EmployeeSalesScope

    from routes import portal_session as central
    from utils.native_employee_pilot import NativeEmployeePilot

    sys.modules["employee_sales_mount"] = overlay
    from sales_private_mount import BoundPreview

    def uid(cookie):
        return central._session_db_key(cookie, bytes.fromhex(SECRET))

    user = {
        "user_id": 11,
        "login": "ter11",
        "full_name": "ТУ А",
        "position": "Территориальный управляющий",
        "is_admin": True,
        "is_super_admin": False,
        "is_fired": False,
        "is_blocked": False,
        "permissions": {"sales_access": True, "timesheet_access": True},
        "restaurant_key": None,
        "additional_restaurant_keys": [],
        "office_employee": False,
    }
    state["actor"] = user
    keyed = {
        uid(TU): user,
        uid(MOBILE): user,
        uid(OTHER): dict(user, user_id=12, login="ter12", full_name="ТУ Б"),
        uid(DENIED): dict(user, user_id=13, login="test13", position="Повар", is_admin=False),
        uid(OWNER): dict(
            user, user_id=14, login="own14", position="Руководитель проекта", is_super_admin=True
        ),
    }

    class Backend(NativeEmployeePilot):
        def session_user(self, key):
            return dict(keyed[key]) if key in keyed and not state.get("revoked") else None

    doc = {
        "observed_at": datetime.now(UTC).isoformat(),
        "names": {r[0]: r[1] for r in (A, B)},
        "days": [
            {
                "day": str(TODAY - timedelta(days=1)),
                "points": [{"key": r[0], "coverage": "UNKNOWN_NO_ROWS", "turnover": None} for r in (A, B)],
            },
            {
                "day": str(TODAY),
                "points": [{"key": r[0], "coverage": "PRESENT", "turnover": "20.00"} for r in (A, B)],
            },
        ],
    }
    preview = object.__new__(BoundPreview)
    preview.read = lambda: doc

    async def sales_directory():
        return [{"key": k, "name": n, "active": True, "territory_manager_id": m} for k, n, m in (A, B)]

    async def receipts(actor, module):
        if state.get("hold") == module:
            return None
        points = {11: (A,), 12: (B,), 13: (A,), 14: (A, B)}[actor["user_id"]]
        if state.get("rotate"):
            state["revision"] += 1
        if state.get("revoke_in_read"):
            state["revoked"] = True
        return Receipt(
            actor["user_id"],
            module,
            str(state["revision"]),
            time.time() + state.get("ttl", 60),
            str(TODAY - timedelta(days=70)),
            str(TODAY + timedelta(days=70)),
            state.get("points", points),
        )

    mount = overlay.EmployeeSalesMount(preview, EmployeeSalesScope(sales_directory))
    app = launch.build(backend or Backend(denied, denied), sales_mount=mount)
    app.middlewares.insert(0, isolated(receipts, channels))
    return app, central.PORTAL_COOKIE_NAME


def sql_boundary(module, connect):
    schema = MODULES[module]
    other = MODULES["schedule" if module == "time" else "time"]
    with closing(connect()) as conn, conn.cursor() as cur:
        conn.autocommit = True
        cur.execute("SELECT session_user")
        assert cur.fetchone() == ("test_" + schema,)
        cur.execute("SET ROLE " + schema + "_reader")
        cur.execute("SELECT count(*) FROM " + schema + ".users")
        assert cur.fetchone() == (0,)
        cur.execute('SELECT set_config(\'wk.points\',\'["alpha","office","closed"]\',false)')
        cur.execute("SELECT user_id FROM " + schema + ".users")
        assert cur.fetchall() == [(101,)]
        for statement in [
            "SELECT password_hash FROM public.users",
            "SELECT * FROM public.schedule_days",
            "SELECT * FROM public.timesheet_records",
            "SELECT * FROM " + other + ".users",
            "SET ROLE " + other + "_reader",
            "SET ROLE " + schema + "_owner",
            "CREATE TEMP TABLE fail_closed(x int)",
            "CREATE TABLE " + schema + ".forbidden(x int)",
            "DELETE FROM " + schema + ".restaurants",
        ]:
            try:
                cur.execute(statement)
            except psycopg2.errors.InsufficientPrivilege:
                continue
            raise AssertionError(statement)
    print("NOLOGIN isolation OK", module, flush=True)


async def api_tests(http, server, cookie, state, channels):
    async def call(path, payload=None, who=TU, status=200, extra=None, method=None):
        verb = method or ("GET" if payload is None else "POST")
        headers = {"Host": HOST}
        if who:
            headers["Cookie"] = cookie + "=" + who
        if path.startswith(TIME):
            headers["X-Wokker-Portal"] = "timesheet"
        if verb == "POST":
            headers["Origin"] = ORIGIN
        if payload is not None:
            headers["Content-Type"] = "application/json"
        headers.update(extra or {})
        body = (
            payload if type(payload) is bytes else None if payload is None else json.dumps(payload).encode()
        )
        async with http.request(
            verb, server.make_url(path), headers=headers, data=body, allow_redirects=False
        ) as r:
            raw = await r.text()
            assert r.status == status, (path, r.status, status, raw[:100])
            assert not any(token in raw for token in NEVER)
            if status == 200:
                assert "no-store" in r.headers.get("Cache-Control", "")
                assert not r.cookies
                return json.loads(raw)
            assert "Тестовый повар" not in raw

    workspace = await call("/api/portal/workspace")
    assert set(workspace["connected_modules"]) >= {"time", "schedule", "sales"}, workspace
    await call(TIME + "workspace")
    await call(TIME + "restaurants", method="POST")
    await call(TIME + "approval/overview?month=" + str(TODAY.replace(day=1)))
    for op in ("restaurants", "overview"):
        await call(SCHEDULE + op, {"monday": str(MONDAY)})
    a, b, w, q = await asyncio.gather(
        call(TIME + "matrix", MATRIX),
        call(TIME + "matrix", MATRIX, OTHER),
        call(SCHEDULE + "week", WEEK),
        call(SCHEDULE + "week", dict(WEEK, restaurant_key="beta"), OTHER),
    )
    assert a["employees"][0]["imported_by_date"][str(TODAY)]["alpha"]["minutes"] == 360
    for data, uid in [(a, 101), (b, 102), (w["data"], 101), (q["data"], 102)]:
        assert [x["user_id"] for x in data["employees"]] == [uid]
        assert ("beta" if uid == 101 else "alpha") not in json.dumps(data)
    assert not w["data"]["can_edit"] and not any(day["can_edit"] for day in w["data"]["days"])
    assert w["data"]["days"][TODAY.weekday()]["shifts"][0]["breaks"] == [[720, 750]]
    assert len((await call(TIME + "matrix", MATRIX, OWNER))["employees"]) == 2
    for page in ["/timesheet", "/schedule"]:
        for who, code in [(None, 401), ("Z" * 43, 401), (DENIED, 403), (MOBILE, 403)]:
            await call(page, who=who, status=code)
        await call(page + "?uid=11", status=404)
        await call(page, status=403, extra={"Cookie": cookie + "=" + TU + "; " + cookie + "=" + OTHER})
    await call(SCHEDULE + "week", dict(WEEK, restaurant_key="beta"), status=403)
    await call(SCHEDULE + "week", dict(WEEK, user_id=12), status=400)
    await call(SCHEDULE + "week", dict(WEEK, monday=str(MONDAY + timedelta(days=140))), status=403)
    await call(SCHEDULE + "week", b'{"monday":0,"monday":1}', status=400)
    await call(TIME + "matrix", dict(MATRIX, include_edits=1), status=400)
    await call(TIME + "matrix", MATRIX, extra={"Cookie": "legacy_timesheet=old"}, status=403)
    await call(SCHEDULE + "week", WEEK, extra={"X-Forwarded-Host": "elsewhere"}, status=403)
    for endpoint in [
        TIME + "workspace",
        TIME + "individual-rate",
        TIME + "settings/save",
        TIME + "import_attendance",
        TIME + "export_excel",
        SCHEDULE + "settings/company/save",
    ]:
        await call(endpoint, {}, status=404)
    state["hold"] = "time"
    held = await call("/api/portal/workspace")
    assert "time" in held["held_modules"] and "time" not in held["connected_modules"]
    assert "sales" in held["connected_modules"] and "schedule" in held["connected_modules"]
    state.pop("hold")
    for extra in [
        {"Origin": "null"},
        {"Authorization": "Bearer fixture"},
        {"X-Forwarded-For": "127.0.0.1"},
        {"Host": "localhost"},
        {"X-Wokker-Portal": "sales"},
        {"X-Wokker-User": "11"},
    ]:
        await call(TIME + "matrix", MATRIX, status=403, extra=extra)
    for route in [
        TIME + "login",
        TIME + "save_cell",
        TIME + "approval/transition",
        SCHEDULE + "day/save",
        SCHEDULE + "day/publish",
        SCHEDULE + "settings",
        "/api/schedule/week",
        "/api/portal/timesheet/restaurants",
    ]:
        await call(route, {}, status=404)
    for k, v in [("is_fired", True), ("is_blocked", True), ("position", "Тайный гость"), ("permissions", {})]:
        old = state["actor"][k]
        state["actor"][k] = v
        await call(TIME + "matrix", MATRIX, status=403)
        state["actor"][k] = old
    for k, v in [
        ("points", (B,)),
        ("ttl", -1),
        ("hold", "schedule"),
        ("rotate", True),
        ("revoke_in_read", True),
    ]:
        state[k] = v
        await call(SCHEDULE + "week", WEEK, status=403)
        state.pop(k)
    await call(TIME + "workspace", status=401)
    state.pop("revoked")
    state["points"] = (("alpha", "Изменена", 11),)
    await call(TIME + "matrix", MATRIX, status=503)
    state.pop("points")
    peer = channels["time"]
    old = peer.secret
    from channel import Channel

    channels["time"] = Channel("time", peer.path, peer.uid, os.urandom(32))
    await call(TIME + "matrix", MATRIX, status=503)
    channels["time"] = Channel("time", peer.path + ".absent", peer.uid, old)
    await call(TIME + "matrix", MATRIX, status=503)
    channels["time"] = peer
    await call(TIME + "matrix", MATRIX)
    # Only the disposable fixture admin may construct missing/corrupt source data.
    work = Path(peer.path).parent.parent
    with (
        closing(
            psycopg2.connect(
                dbname="wk_read_test",
                user="fixture_admin",
                host=str(work / "pgsocket"),
                port=55717,
                password=(work / "admin").read_text().strip(),
            )
        ) as db,
        db.cursor() as cur,
    ):
        db.autocommit = True
        cur.execute("INSERT INTO attendance_import_days VALUES(102,current_date,60,'work','alpha')")
        await call(TIME + "matrix", MATRIX, who=OTHER, status=503)
        cur.execute("DELETE FROM attendance_import_days WHERE user_id=102")
        cur.execute(
            "UPDATE schedule_days SET shifts=jsonb_set(shifts,'{0,assignment_home}','true') WHERE restaurant_key='alpha'"
        )
        await call(SCHEDULE + "week", WEEK, status=503)
        cur.execute(
            "UPDATE schedule_days SET shifts=shifts #- '{0,assignment_home}' WHERE restaurant_key='alpha'"
        )
        cur.execute("UPDATE restaurants SET territory_manager_id=12 WHERE key='alpha'")
        await call(TIME + "matrix", MATRIX, status=503)
        await call(SCHEDULE + "week", WEEK, status=503)
        cur.execute("UPDATE restaurants SET territory_manager_id=11 WHERE key='alpha'")
    print("Portal API, revocation, concurrency, scope and failures OK", flush=True)


def real_auth(work):
    import secrets

    from utils.native_employee_pilot import NativeEmployeePilot
    from utils.security import hash_password

    def connection(role):
        return psycopg2.connect(
            dbname="postgres",
            user="fixture_employee_" + role,
            host=str(work / "pgsocket"),
            port=55717,
            password=(work / role).read_text().strip(),
            connect_timeout=3,
        )

    def update(query, params=()):
        with (
            closing(
                psycopg2.connect(
                    dbname="postgres",
                    user="fixture_admin",
                    host=str(work / "pgsocket"),
                    port=55717,
                    password=(work / "admin").read_text().strip(),
                )
            ) as conn,
            conn,
            conn.cursor() as cur,
        ):
            cur.execute(query, params)
            assert cur.rowcount == 1

    password = secrets.token_urlsafe(24)
    update(
        """INSERT INTO public.users(user_id,login,full_name,position,is_admin,is_super_admin,
              is_fired,is_blocked,permissions,additional_restaurant_keys,office_employee,password_hash)
              VALUES (11,'ter11','ТУ А','Территориальный управляющий',true,false,false,false,
                      '{"timesheet_access":true,"sales_access":true}','{}',false,%s)""",
        (hash_password(password),),
    )
    backend = NativeEmployeePilot(lambda: connection("login"), lambda: connection("session"))
    return backend, password, lambda: update("UPDATE public.users SET permissions='{}' WHERE user_id=11")


async def browser_tests(http, server, cookie, password, revoke):
    import ssl
    import subprocess
    from tempfile import TemporaryDirectory

    from aiohttp import web

    events, errors = [], []

    async def proxy(request):
        headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in ("connection", "content-length", "accept-encoding")
        }
        assert headers.get("Host") == HOST
        body = await request.read()
        async with http.request(
            request.method,
            server.make_url(request.rel_url),
            headers=headers,
            data=body,
            allow_redirects=False,
        ) as response:
            out = {
                k: v
                for k, v in response.headers.items()
                if k.lower() not in ("connection", "content-encoding", "content-length", "transfer-encoding")
            }
            events.append((request.method, request.path, response.status))
            return web.Response(status=response.status, headers=out, body=await response.read())

    with TemporaryDirectory() as private:
        cert, key = Path(private) / "cert.pem", Path(private) / "key.pem"
        await asyncio.to_thread(
            subprocess.run,
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=" + HOST,
                "-keyout",
                str(key),
                "-out",
                str(cert),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        front = web.Application()
        front.router.add_route("*", "/{tail:.*}", proxy)
        edge = TestServer(front, scheme="https")
        await edge.start_server(ssl=tls)
        async with AsyncExitStack() as stack:
            stack.push_async_callback(edge.close)
            pw = await stack.enter_async_context(async_playwright())
            browser = await pw.chromium.launch(
                executable_path=os.getenv("CHROMIUM") or None,
                headless=True,
                args=[
                    "--no-proxy-server",
                    "--host-resolver-rules=MAP "
                    + HOST
                    + ":443 127.0.0.1:"
                    + str(edge.port)
                    + ", MAP * ~NOTFOUND",
                ],
            )
            stack.push_async_callback(browser.close)
            ctx = await browser.new_context(
                service_workers="block", viewport={"width": 1440, "height": 920}, ignore_https_errors=True
            )

            async def no_external(route):
                u = urlsplit(route.request.url)
                if u.scheme == "https" and u.netloc == HOST:
                    await route.continue_()
                else:
                    await route.abort()

            await ctx.route("**/*", no_external)

            page = await ctx.new_page()
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            try:
                assert (await page.goto(ORIGIN + "/")).status == 200
                await page.locator("#username").fill("ter11")
                await page.locator("#password").fill(password)
                async with page.expect_response(
                    lambda r: r.url == ORIGIN + "/api/portal/login" and r.status == 200
                ):
                    await page.locator("#submit").click()
                await page.locator('a[href="/timesheet"]').first.click()
                issued = await ctx.cookies()
                assert (
                    len(issued) == 1
                    and issued[0]["name"] == cookie
                    and issued[0]["secure"]
                    and issued[0]["httpOnly"]
                )
                await page.locator('[data-page="1"]:visible').first.click()
                await page.locator("#employees").get_by_text("Тестовый повар А", exact=False).first.wait_for()
                assert await page.locator("#employees button:enabled").count() == 0
                async with page.expect_response(
                    lambda r: r.url == ORIGIN + TIME + "matrix" and r.status == 200
                ):
                    await page.locator("#period").select_option("week")
                await (
                    page.locator("#matrix-restaurant-summary")
                    .get_by_text("Точка А", exact=False)
                    .first.wait_for()
                )
                assert "Тестовый повар Б" not in await page.locator("body").inner_text()
                await page.locator("#portal-timesheet-home").click()
                await page.locator('a[href="/schedule"]').first.click()
                await page.locator("#grid").wait_for()
                await page.get_by_text("Тестовый повар А", exact=False).first.wait_for()
                assert not await page.locator("#save").is_visible()
                assert not await page.locator("#publish").is_visible()
                assert "Точка Б" not in await page.locator("body").inner_text()
                async with page.expect_response(
                    lambda r: r.url == ORIGIN + SCHEDULE + "week" and r.status == 200
                ):
                    await page.locator("#next").click()
                await page.locator("#portal-home").click()
                await page.locator('a[href="/sales"]').first.click()
                await page.wait_for_url(ORIGIN + "/sales/mobile")
                await page.locator("#preview-rows").get_by_text("Точка А", exact=False).first.wait_for()
                assert "Точка Б" not in await page.locator("#preview-rows").inner_text()
                assert not errors, errors
                # The stock anonymous entry probes the held guest route before login.
                login = events.index(("POST", "/api/portal/login", 200))
                assert all(
                    e[2] < 400
                    or e in [("GET", "/api/portal/workspace", 401), ("GET", "/api/control/guest/home", 404)]
                    for e in events[:login]
                )
                assert all(e[2] < 400 and e[1] != "/api/portal/launch" for e in events[login:]), events
                assert await ctx.cookies() == issued
                revoke()
                assert (await page.goto(ORIGIN + "/schedule")).status == 401
                assert (await page.goto(ORIGIN + "/timesheet")).status == 401
            except Exception:
                print("Browser diagnostics", events[-22:], errors, flush=True)
                raise
            print(
                "Chromium HTTPS / → Табель → Расписание → Sales, one native login, same session and revocation trigger OK",
                flush=True,
            )


async def main():
    for path in PINS:
        source(path)
    work = Path(sys.argv[1])
    assert (
        work.parent == Path("/tmp")
        and work.name.startswith("wk-original.")
        and work.stat().st_uid == os.getuid()
    )
    state = {"revision": 1}
    channels = {}
    async with AsyncExitStack() as stack:
        for module in MODULES:
            folder = work / module

            def connect(m=module, f=folder):
                return connection(m, f, work / "pgsocket")

            sql_boundary(module, connect)
            channels[module] = channel(module, folder)
            if "--containers" not in sys.argv:
                server = await channels[module].listen(Worker(module, connect))
                await stack.enter_async_context(server)
        app, cookie = portal(channels, state)
        server = await stack.enter_async_context(TestServer(app))
        http = await stack.enter_async_context(ClientSession(cookie_jar=DummyCookieJar()))
        await api_tests(http, server, cookie, state, channels)
        backend, password, revoke = real_auth(work)
        app, cookie = portal(channels, {"revision": 1}, backend)
        live_test = await stack.enter_async_context(TestServer(app))
        await browser_tests(http, live_test, cookie, password, revoke)


if __name__ == "__main__":
    asyncio.run(main())
