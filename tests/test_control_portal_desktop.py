"""Portal owner or qualified HR uses the original Control API without issuing a Control token."""
import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from multidict import CIMultiDict

from routes import control, portal_session


def test_portal_control_rechecks_owner_origin_and_release(monkeypatch):
    cookie = "A" * 43
    user = {"user_id": 7, "full_name": "Владелец", "is_super_admin": True}
    sessions = {"active": True}
    calls = []

    for key, value in {
        "WOKKER_PORTAL_PILOT": "1",
        "WOKKER_PORTAL_PRIMARY": "1",
        "WOKKER_PORTAL_SESSION_SECRET": "A1" * 32,
    }.items():
        monkeypatch.setenv(key, value)

    async def lookup(fn, key):
        calls.append(fn.__name__)
        if fn is portal_session._sync_get_session_user:
            assert key == portal_session._session_db_key(cookie, bytes.fromhex("A1" * 32))
            return 7 if sessions["active"] else None
        assert fn is portal_session._sync_get_user and key == 7
        return dict(user)

    def unexpected_bearer(_request):
        raise AssertionError("Portal request must not fall back to a Control bearer")

    monkeypatch.setattr(portal_session, "_run", lookup)
    monkeypatch.setattr(control, "token_hash", unexpected_bearer)

    def request(path="/api/control/me", method="POST", **headers):
        values = CIMultiDict({
            "Host": "wokkeruser.ru", "Origin": "https://wokkeruser.ru",
            "X-Wokker-Portal": "control", "X-Control-Session": "desktop",
            "Cookie": f"{portal_session.PORTAL_COOKIE_NAME}={cookie}",
        })
        values.update(headers)
        return make_mocked_request(method, path, headers=values, app=web.Application())

    response = asyncio.run(control.me(request()))
    assert response.status == 200 and not response.cookies
    principal = json.loads(response.text)
    assert principal["client_kind"] == "desktop" and principal["can_manage_reports"]
    assert principal["can_view_receipts"] and not principal["can_self_start"]
    assert "token" not in principal

    for endpoint in (control.login, control.resume_session, control.logout):
        denied = asyncio.run(endpoint(request()))
        assert denied.status == 403 and not denied.cookies

    calls.clear()
    rejected = [
        request(**{"Origin": "https://other.invalid"}),
        request(**{"Host": "other.invalid"}),
        request(**{"Origin": ""}),
        request(**{"Sec-Fetch-Site": "cross-site"}),
        request(**{"X-Wokker-Portal": "sales"}),
        request("/api/control/checks/complete"),
        request("/api/control/checks/self-start"),
    ]
    for req in rejected:
        assert asyncio.run(control.control_user(req)) is None
    assert not calls

    assert asyncio.run(control.control_user(request("/api/control/photos/1", "GET",
                                                       **{"Origin": ""})))
    sessions["active"] = False
    assert asyncio.run(control.control_user(request())) is None
    sessions["active"] = True

    user.update(is_super_admin=False, is_admin=True, position="HR",
                permissions={"control_access": True})
    hr = asyncio.run(control.me(request()))
    assert hr.status == 200 and not hr.cookies and json.loads(hr.text)["can_manage_reports"]
    user.pop("permissions")
    assert asyncio.run(control.control_user(request())) is None

    for fields in [
        {"is_super_admin": False, "position": "Территориальный управляющий",
         "permissions": {"control_access": True, "control_view_all": True}},
        {"is_super_admin": False, "is_admin": True, "position": "HR"},
        {"is_super_admin": False, "is_admin": True, "position": "Руководитель проекта",
         "permissions": {"control_access": True, "control_view_all": True}},
        {"is_super_admin": True, "position": "Тайный гость"},
        {"is_super_admin": True, "is_fired": True},
    ]:
        user.update(fields)
        assert asyncio.run(control.control_user(request())) is None
        for key in fields:
            user.pop(key)
        user["is_super_admin"] = True

    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "0")
    calls.clear()
    assert asyncio.run(control.control_user(request())) is None
    assert not calls
