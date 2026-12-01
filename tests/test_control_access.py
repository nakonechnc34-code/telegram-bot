from types import SimpleNamespace
from routes.control import control_allowed, token_hash

def test_explicit_permission():
    assert not control_allowed({"permissions": {"control_access": True}})
    assert control_allowed({"is_admin": True, "permissions": {"control_access": True}})
    assert control_allowed({"position": "УС", "permissions": {"control_access": True}})
    assert control_allowed({"position": "Территориальный управляющий", "permissions": {"control_access": True}})
    assert control_allowed({"permissions": {"control_access": True, "control_view_all": True}})
    assert not control_allowed({"permissions": {"control_view_all": True}})
    assert not control_allowed({"permissions": {"sales_access": True}})
    assert not control_allowed({"permissions": {"control_access": "true"}})
    assert not control_allowed({"is_admin": True})
    assert not control_allowed({"permissions": "invalid"})

def test_super_and_fired():
    assert control_allowed({"is_super_admin": True})
    assert not control_allowed({"is_super_admin": True, "is_fired": True})
    assert not control_allowed({"permissions": {"control_access": True}, "is_fired": True})

def test_bearer_only():
    assert token_hash(SimpleNamespace(headers={}, query={"token": "a"*64})) is None
    assert token_hash(SimpleNamespace(headers={"Authorization": "Bearer short"})) is None
    assert token_hash(SimpleNamespace(headers={"Authorization": "Bearer "+"a"*64})) is not None


def test_resume_cookie_security_and_origin():
    from aiohttp import web
    from routes import control
    request = SimpleNamespace(host="wokkeruser.ru", headers={
        "Origin": "https://wokkeruser.ru", "Sec-Fetch-Site": "same-origin",
        "X-Control-Session": "mobile"})
    assert control.browser_session_kind(request) == "mobile"
    for headers in [
        {},
        {"X-Control-Session": "invalid"},
        {"X-Control-Session": "mobile", "Sec-Fetch-Site": "cross-site"},
        {"X-Control-Session": "mobile", "Sec-Fetch-Site": "same-site"},
        {"X-Control-Session": "mobile", "Origin": "https://evil.example"},
        {"X-Control-Session": "mobile", "Origin": "null"},
    ]:
        assert control.browser_session_kind(SimpleNamespace(host="wokkeruser.ru", headers=headers)) is None
    response = control.set_resume_cookie(web.json_response({}), "mobile", "a" * 64)
    cookie = response.cookies[control.SESSION_COOKIE_NAMES["mobile"]]
    assert cookie["httponly"] and cookie["secure"] and cookie["samesite"] == "Strict"
    assert cookie["path"] == "/api/control" and str(cookie["max-age"]) == "43200"
    assert control.SESSION_COOKIE_NAMES["desktop"] not in response.cookies
    assert control.token_hash(SimpleNamespace(headers={}, cookies={cookie.key: cookie.value})) is None
    cleared = control.clear_resume_cookie(web.json_response({}), "mobile")
    assert str(cleared.cookies[cookie.key]["max-age"]) == "0"


def test_resume_missing_or_cross_origin_never_queries_database(monkeypatch):
    import asyncio
    from unittest.mock import Mock
    from routes import control
    pool = Mock(side_effect=AssertionError("unexpected database access"))
    monkeypatch.setattr(control.db, "get_pool", pool)
    req = SimpleNamespace(app={}, headers={"X-Control-Session": "mobile"}, cookies={})
    assert asyncio.run(control.resume_session(req)).status == 401
    req.headers["Sec-Fetch-Site"] = "cross-site"
    req.cookies[control.SESSION_COOKIE_NAMES["mobile"]] = "a" * 64
    assert asyncio.run(control.resume_session(req)).status == 403
    pool.assert_not_called()
