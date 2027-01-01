"""The original timesheet can use the portal cookie, without legacy session issuance."""
import asyncio

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from routes import portal_session as session, timesheet, timesheet_payments


def test_original_timesheet_uses_one_revocable_cookie_and_keeps_legacy_transport(monkeypatch):
    cookie = "q" * 43
    secret = "18" * 32
    user = {"user_id": 11, "position": "Территориальный управляющий",
            "is_admin": True, "permissions": {"timesheet_access": True}}
    accounts = {11: user}
    sessions = {session._session_db_key(cookie, bytes.fromhex(secret)): 11}
    extracted = []
    calls = []

    for key, value in (("WOKKER_PORTAL_PILOT", "1"), ("WOKKER_PORTAL_PRIMARY", "1"),
                       ("WOKKER_PORTAL_SESSION_SECRET", secret)):
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(session, "_sync_get_session_user", sessions.get)
    monkeypatch.setattr(session, "_sync_get_user", accounts.get)
    monkeypatch.setattr(timesheet, "_sync_timesheet_session", lambda token: user if token == "legacy" else None)

    async def extract(request, *, allow_query):
        extracted.append(request)
        assert not allow_query
        return "legacy"

    monkeypatch.setattr(timesheet, "_extract_token", extract)

    def rests(current):
        calls.append(current)
        return [{"key": "mine", "name": "Мой ресторан"}]

    monkeypatch.setattr(timesheet, "_sync_timesheet_restaurants", rests)

    def req(method="POST", path="/api/timesheet/restaurants", *, host=session.PORTAL_HOST,
            origin=session.PORTAL_ORIGIN, marker=True, signed_in=True):
        headers = {"Host": host}
        if marker:
            headers["X-Wokker-Portal"] = "timesheet"
        if origin is not None:
            headers["Origin"] = origin
        if signed_in:
            headers["Cookie"] = f"{session.PORTAL_COOKIE_NAME}={cookie}"
        return make_mocked_request(method, path, headers=headers, app=web.Application())

    async def scenario():
        current = req()
        assert await timesheet._timesheet_user(current) == (user, None)
        assert (await timesheet.handle_timesheet_restaurants(current)).status == 200
        assert calls == [user]

        # A portal marker never falls back to a bearer or authenticates on its own.
        for denied in (req(signed_in=False), req(origin=None), req(host="other.invalid"),
                       req(origin="https://other.invalid")):
            assert await timesheet._timesheet_user(denied) == (None, 401)
        assert not extracted

        # A TU must not gain financial authority just because the transport changed.
        financial = req("GET", "/api/timesheet/payment-registers", origin=None)
        assert (await timesheet_payments.registers(financial)).status == 403
        assert (await timesheet.handle_workspace_settings(req("POST", "/api/timesheet/workspace"))).status == 403
        assert (await timesheet.handle_approval_transition(req(origin="https://other.invalid"))).status == 401

        user["permissions"] = {}
        assert await timesheet._timesheet_user(current) == (None, 403)
        user["permissions"] = {"timesheet_access": True}
        user["position"] = "Тайный гость"
        assert await timesheet._timesheet_user(current) == (None, 401)
        user["position"] = "Территориальный управляющий"

        sessions.clear()
        assert await timesheet._timesheet_user(current) == (None, 401)
        # Excel's independent own-account legacy fallback must not override a dead portal session.
        async def unneeded(_):
            raise AssertionError("Portal should not fall back to external web auth")

        monkeypatch.setattr(timesheet, "get_auth_user", unneeded)
        export = req("GET", "/api/timesheet/export_excel?only_me=true", origin=None)
        assert (await timesheet.handle_timesheet_export_excel(export)).status == 401

        monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "0")
        assert await timesheet._timesheet_user(current) == (None, 401)
        legacy = req(marker=False, signed_in=False)
        assert await timesheet._timesheet_user(legacy) == (user, None)
        assert extracted == [legacy]

    asyncio.run(scenario())
