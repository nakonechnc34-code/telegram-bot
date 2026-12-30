"""Run the *actual* app.py router over loopback, without startup workers or a database."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_actual_portal_http_inventory_and_private_reader_rollback():
    # Separate imports avoid app.py's module-global serializer / router and keep
    # startup disabled. No inherited service/database/provider credentials.
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "SYSTEMROOT", "LANG")
           if k in os.environ}
    env.update(PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1",
               PYTHON_DOTENV_DISABLED="1", ENV="development",
               DATABASE_URL="postgresql://fixture:fixture@127.0.0.1:1/unreachable",
               ADMIN_PASSWORD="fixture-only-not-a-real-password",
               WOKKER_PORTAL_PILOT="1", WOKKER_PORTAL_PRIMARY="1",
               WOKKER_PORTAL_SESSION_SECRET="ab" * 32)
    inventories = []
    for mode in ("off", "fixture", "off"):
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), mode],
                                cwd=ROOT, env=env, text=True, capture_output=True, timeout=90)
        assert result.returncode == 0, result.stdout + result.stderr
        inventories.append(next(line for line in result.stdout.splitlines()
                                if line.startswith("ROUTE_INVENTORY ")))
    assert inventories[0] == inventories[1] == inventories[2]


async def exercise(mode):
    # Prevent any .env lookup even with older python-dotenv releases.
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    import app as entry
    from routes import portal_sales, portal_session, sales
    from utils import portal_sales_mount

    actual = entry.app
    assert portal_sales.OVERVIEW_READER not in actual
    before = portal_sales_mount.route_inventory(actual)
    assert len(before) > 100
    identity = {"user_id": 41, "login": "lab01", "full_name": "Fixture", "position": "Owner",
                "is_super_admin": True, "is_admin": True, "is_fired": False}
    current = dict(identity)
    cookie = "x" * 43
    key = portal_session._session_db_key(cookie, portal_session._portal_secret())
    alive = True
    backend_down = False
    delegated, local, legacy, session_reads = [], [], [], []

    async def session_run(fn, *args):
        nonlocal alive
        if fn is portal_session._sync_get_session_user:
            session_reads.append(args)
            return identity["user_id"] if alive and args == (key,) else None
        if fn is portal_session._sync_get_user:
            assert args == (identity["user_id"],)
            return dict(current)
        if fn is portal_session._sync_delete_session:
            assert args == (key,)
            alive = False
            return None
        raise AssertionError("Unexpected session operation")

    class Pool:
        def acquire(self):
            return self
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        async def fetch(self, query, *args):
            assert "FROM restaurants r" in query
            return [{"key": "a", "name": "A"}, {"key": "b", "name": "B"},
                    {"key": "office", "name": "Офис"}]

    async def allowed_territory(fn, *args):
        assert fn is sales._sync_get_tu_rests and args == (identity["user_id"],)
        return ["a"]

    async def legacy_user(request):
        legacy.append(request.path)
        return dict(identity) if request.headers.get("Authorization") == "Bearer fixture" else None

    async def local_report(pool, body, **kwargs):
        local.append(tuple(kwargs["scoped_keys"]))
        return web.json_response({"local": True, "keys": list(kwargs["scoped_keys"])})

    async def private_reader(keys, now, view, refresh):
        delegated.append((tuple(keys), view, refresh))
        if backend_down:
            return web.json_response({"error": "HOLD"}, status=503)
        return web.json_response({"private": True, "keys": keys})

    portal_session._run = session_run
    sales.db.get_pool = lambda app: Pool()
    sales.db._run = allowed_territory
    sales._sales_user = legacy_user
    portal_sales._sales_user = legacy_user
    sales._dashboard_for_scope = local_report

    # A missing original app registration must not acquire an adapter.
    empty = web.Application()
    try:
        portal_sales_mount.mount_fixture_reader(empty, private_reader)
    except RuntimeError:
        pass
    else:
        raise AssertionError("incomplete router accepted")
    assert portal_sales.OVERVIEW_READER not in empty
    if mode == "fixture":
        portal_sales_mount.mount_fixture_reader(actual, private_reader)
        try:
            portal_sales_mount.mount_fixture_reader(actual, private_reader)
        except RuntimeError:
            pass
        else:
            raise AssertionError("duplicate mount accepted")
    assert before == portal_sales_mount.route_inventory(actual)

    # No app.main(), database initialization, migration or worker startup.
    # Only the existing router, production middleware and request handlers run.
    actual.on_startup.clear()
    actual.on_shutdown.clear()
    actual.on_cleanup.clear()
    headers = {"Host": portal_session.PORTAL_HOST,
               "Origin": portal_session.PORTAL_ORIGIN, "Sec-Fetch-Site": "same-origin",
               "Cookie": f"{portal_session.PORTAL_COOKIE_NAME}={cookie}"}
    desktop = dict(headers, **{"X-Wokker-Portal": "sales"})
    report = "/api/portal/sales/overview"
    overview = {"period": "1d", "mobile_summary": True}
    dash = {"period": "1d", "live_turnover": "include"}

    async with TestClient(TestServer(actual)) as client:
        async def request(method, path, *, h=headers, body=None, status=200):
            result = await client.request(method, path, headers=h, json=body,
                                          allow_redirects=False)
            raw = await result.read()
            assert result.status == status, (path, result.status, raw[:200])
            return result, json.loads(raw) if result.content_type == "application/json" else raw

        await request("GET", "/")
        await request("GET", "/api/portal/session")
        result, data = await request("POST", report, body=overview)
        assert result.headers["Cache-Control"] == "no-store"
        assert data == ({"private": True, "keys": ["a", "b"]} if mode == "fixture"
                        else {"local": True, "keys": ["a", "b"]})
        _, data = await request("POST", "/api/sales/dashboard", h=desktop, body=dash)
        assert data.get("private" if mode == "fixture" else "local") is True
        previous = len(delegated)
        await request("POST", report, body=dict(overview, restaurant_keys=["office"]), status=403)
        await request("POST", report, body=dict(overview, restaurant_keys=["foreign"]), status=403)
        for h in (dict(headers, Host="other.invalid"), dict(headers, Origin="https://other.invalid"),
                  dict(headers, Cookie=""), dict(headers, Cookie=f"{portal_session.PORTAL_COOKIE_NAME}=" + "y"*43)):
            await request("POST", report, h=h, body=overview, status=401)
        await request("POST", "/api/sales/dashboard", body=dash, status=403)
        await request("POST", "/api/sales/dashboard",
                      h=dict(desktop, Cookie="", Authorization="Bearer fixture"), body=dash, status=401)
        await request("POST", "/api/sales/dashboard",
                      h=dict(desktop, **{"X-Wokker-Portal": "other"}), body=dash, status=403)
        _, data = await request("POST", report, body=dict(overview, channel="hall"))
        assert data["local"]
        _, data = await request("POST", report, body=dict(overview, period="7d"))
        assert data["local"]
        _, data = await request("POST", "/api/sales/android-mobile/overview", body=overview,
                                h=dict(headers, Cookie="", Authorization="Bearer fixture"))
        assert data["local"]
        assert len(delegated) == previous
        # The existing desktop TU territory and mobile TU read-only policy stay
        # exactly as implemented in sales.py, not inferred from a client header.
        current.update(is_super_admin=False, position="Территориальный управляющий",
                       permissions={"sales_access": True})
        _, data = await request("POST", "/api/sales/dashboard", h=desktop, body=dash)
        assert data["keys"] == ["a"]
        _, data = await request("POST", report, body=overview)
        assert data["keys"] == ["a", "b"]
        previous = len(delegated)
        current["permissions"] = {}
        await request("POST", report, body=overview, status=403)
        current.update(position="Сотрудник", is_admin=False)
        await request("POST", report, body=overview, status=403)
        current.update(position="Тайный гость")
        await request("POST", report, body=overview, status=401)
        assert len(delegated) == previous
        current.clear()
        current.update(identity)
        backend_down = True
        if mode == "fixture":
            count = len(local)
            _, data = await request("POST", report, body=overview, status=503)
            assert data == {"error": "HOLD"} and len(local) == count
        await request("GET", "/api/portal/session")
        await request("POST", "/api/portal/logout", body={})
        previous = len(delegated)
        await request("POST", report, body=overview, status=401)
        await request("POST", "/api/sales/dashboard", h=desktop, body=dash, status=401)
        await request("GET", "/api/portal/session", status=401)
        assert len(delegated) == previous
        assert session_reads and all(len(args[0]) == 64 for args in session_reads)
        assert all(path in {"/api/sales/dashboard", "/api/sales/android-mobile/overview"}
                   for path in legacy)
    assert before == portal_sales_mount.route_inventory(actual)
    digest = sha256(json.dumps(before).encode()).hexdigest()
    print("ROUTE_INVENTORY", len(before), digest)


if __name__ == "__main__":
    asyncio.run(exercise(sys.argv[1]))
