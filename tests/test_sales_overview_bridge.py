"""Portal-only delegation: deny before IPC, check both ends of a scoped response."""
import asyncio
from datetime import datetime, timedelta
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import portal_sales, sales
from utils import sales_overview_bridge as bridge


def test_overview_bridge_exact_scope_and_no_auth_transfer(monkeypatch):
    user = {"user_id": 1, "is_super_admin": True, "position": "Owner", "login": "fixture"}
    calls = []

    async def current(request):
        return user

    async def allowed(*args, **kwargs):
        return ["a", "b"]

    async def internal(keys, clock, view, refresh):
        calls.append((keys, view, refresh))
        return web.json_response({"ok": True})

    async def normal(*args, **kwargs):
        return web.json_response({"local": True})

    monkeypatch.setattr(portal_sales, "get_portal_session_user", current)
    monkeypatch.setattr(portal_sales, "_sales_user", current)
    monkeypatch.setattr(sales, "_sales_restaurant_scope", allowed)
    monkeypatch.setattr(sales, "_dashboard_for_scope", normal)
    monkeypatch.setattr(sales.db, "get_pool", lambda app: None)

    async def run(enabled):
        app = web.Application()
        if enabled:
            app[portal_sales.OVERVIEW_READER] = internal
        portal_sales.register_sales(app, None)
        async with TestClient(TestServer(app)) as client:
            url = portal_sales.API + "/overview"
            q = {"mobile_summary": True, "restaurant_keys": ["b"]}
            for path, query in ((portal_sales.ANDROID_API + "/overview", q),
                                (url, dict(q, channel="hall")), (url, dict(q, period="7d"))):
                assert await (await client.post(path, json=query)).json() == {"local": True}
            assert (await client.post(url, json=dict(q, restaurant_keys=["b", "foreign"]))).status == 403
            assert not calls
            res = await client.post(url, json=q, headers={"X-Reader": "1", "Cookie": "x=secret"})
            assert res.headers["Cache-Control"] == "no-store"
            assert await res.json() == ({"ok": True} if enabled else {"local": True})

    asyncio.run(run(False))
    asyncio.run(run(True))
    assert calls == [(["b"], "mobile", False)]


@pytest.mark.parametrize("failure", ["wrong-peer", "wrong-id", "foreign", "duplicate", "month", "malformed"])
def test_bridge_rejects_mismatched_response(monkeypatch, failure):
    now = datetime.now(bridge.CLOCK)
    day = str(now.date())

    class Stream:
        def write(self, data):
            assert failure != "wrong-peer"
            self.ticket = json.loads(data)

        async def drain(self):
            pass

        async def readline(self):
            if failure == "malformed":
                return b"{"
            if failure == "wrong-id":
                self.ticket["id"] = "foreign"
            rows = [{"key": "a"}, {"key": "b"}]
            report = dict(date_from=day, date_to=day, cutoff_hour=now.hour, live_today={"date": day},
                          restaurants=rows, comparisons=rows, discount_month=None)
            if failure == "foreign":
                report["restaurants"] = [{"key": "a"}, {"key": "other"}]
            if failure == "duplicate":
                report["comparisons"] = [rows[0], rows[0]]
            if failure == "month":
                report["discount_month"] = {"restaurants": [{"key": "other"}]}
            return json.dumps({"request": self.ticket, "report": report}).encode()

        def close(self):
            pass

        async def wait_closed(self):
            pass

    async def open_socket(*args, **kwargs):
        stream = Stream()
        return stream, stream

    monkeypatch.setattr(asyncio, "open_unix_connection", open_socket)
    monkeypatch.setattr(bridge, "peer_uid", lambda writer: 999 if failure == "wrong-peer" else 10002)
    res = asyncio.run(bridge.read_overview(["a", "b"], now, "mobile", False))
    assert res.status == 503 and set(json.loads(res.body)) == {"error"}

@pytest.mark.parametrize("view,days", list(bridge.HISTORY_WINDOWS.items()))
def test_completed_history_checks_scope_and_never_uses_live_today(view, days):
    day = datetime.now(bridge.CLOCK).date()
    rows = [{"key": "f01"}, {"key": "f03"}]
    keys = ["f01","f03"]
    body = dict(date_from=str(day-timedelta(days=days)), date_to=str(day-timedelta(days=1)),
                previous_date_from=str(day-timedelta(days=2*days)),
                previous_date_to=str(day-timedelta(days=days+1)),
                live_today=None, cutoff_hour=None, restaurants=rows, comparisons=rows, discount_month=None)
    bridge.validate_scope(body, keys, view, False, str(day), 12)
    for bad in ({"live_today": {}}, {"date_to": str(day)}, {"previous_date_from": str(day)},
                {"comparisons": []}, {"restaurants":[{"key":"f01"},{"key":"f02"}]},
                {"discount_month": {"restaurants": [{"key":"f02"}]}}):
        with pytest.raises(ValueError):
            bridge.validate_scope({**body, **bad}, keys, view, False, str(day), 12)
