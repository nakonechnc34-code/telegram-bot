"""Synthetic localhost PostgreSQL and HTTP enrollment; no Apple network."""
import asyncio
import base64
import os
import sys
import types
from pathlib import Path
from contextlib import contextmanager

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
import psycopg2
import pytest

from routes import portal_ios_news as news, portal_session as portal


def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _pub():
    return _b64(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    ))


def _body(endpoint="https://web.push.apple.com/synthetic"):
    return {"action": "subscribe", "consent": True, "subscription": {
        "endpoint": endpoint, "keys": {"p256dh": _pub(), "auth": _b64(b"0" * 16)}}}


@pytest.mark.parametrize("endpoint", [
    "http://web.push.apple.com/synthetic", "https://web.push.apple.com.example.org/a",
    "https://web.push.apple.com@example.org/a", "https://web.push.apple.com:444/a",
    "https://web.push.apple.com/a?foo", "https://web.push.apple.com/\ta",
    "https://web.push.apple.com", "https://web.push.apple.com//example.org",
])
def test_rejects_noncanonical_apple_endpoints(endpoint):
    assert not news._valid_endpoint(endpoint)


def test_checks_key_point_and_explicit_consent():
    result = _body()
    assert news._parse(result)[0] == result["subscription"]["endpoint"]
    with pytest.raises(ValueError):
        news._parse(dict(result, consent=1))
    result["subscription"]["keys"]["p256dh"] = _b64(b"\x04" + bytes(64))
    with pytest.raises(ValueError):
        news._parse(result)


def test_http_enrollment_with_postgres(monkeypatch):
    # Refuse any destination except the designated disposable test database.
    dsn = "postgresql://test@127.0.0.1:55479/ios_news_synthetic_test"
    if os.getenv("WOKKER_IOS_NEWS_LOCAL_TEST") != "1":
        pytest.skip("isolated PostgreSQL fixture not running")

    @contextmanager
    def connect():
        conn = psycopg2.connect(dsn)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    sql = Path(__file__).resolve().parents[1] / "docs/sql/wokker-ios-news-subscription-draft.sql"
    secret = bytes.fromhex("f0" * 32)
    cookies = ["m." + char * 43 for char in "abcdef"]
    keys = [portal._session_db_key(cookie, secret) for cookie in cookies]
    with connect() as conn, conn.cursor() as c:
        c.execute("""
            CREATE TABLE public.users (user_id bigint PRIMARY KEY, login text UNIQUE, position text,
              is_fired boolean DEFAULT false, is_super_admin boolean DEFAULT false);
            CREATE TABLE public.web_sessions (token text PRIMARY KEY, user_id bigint NOT NULL
              REFERENCES public.users(user_id) ON DELETE CASCADE,
              last_used_at timestamptz NOT NULL DEFAULT now());
            INSERT INTO public.users (user_id, login, position, is_fired) VALUES
              (1,'phone01','Сотрудник',false),(2,'phone02','Сотрудник',false),(3,'guest01','Тайный гость',false),
              (4,'fired01','Сотрудник',true),(5,'expired01','Сотрудник',false);
        """)
        c.execute(sql.read_text())
        for uid, key in enumerate(keys[:5], start=1):
            c.execute("INSERT INTO public.web_sessions(token,user_id) VALUES (%s,%s)", (key, uid))
        c.execute("INSERT INTO public.web_sessions(token,user_id) VALUES (%s,1)", (keys[5],))
        c.execute("UPDATE public.web_sessions SET last_used_at = now() - interval '1000 days' WHERE user_id=5")

    monkeypatch.setattr(news, "get_conn", connect)
    monkeypatch.setitem(sys.modules, "routes.portal_pilot", types.SimpleNamespace(primary_enabled=lambda r: True))
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", secret.hex())
    monkeypatch.setenv("WOKKER_IOS_NEWS_PUBLIC_KEY", _pub())

    async def scenario():
        app = web.Application()
        news.register(app)
        async with TestClient(TestServer(app)) as client:
            async def post(cookie, payload=None, origin=portal.PORTAL_ORIGIN, raw=None):
                headers = {"Host": portal.PORTAL_HOST, "Origin": origin}
                if cookie:
                    headers["Cookie"] = f"{portal.PORTAL_COOKIE_NAME}={cookie}"
                if raw:
                    headers["Content-Type"] = "application/json"
                response = await client.post(news.PATH, headers=headers, json=payload, data=raw)
                assert response.headers["Cache-Control"] == "no-store"
                return response.status

            payload = _body()
            monkeypatch.delenv("WOKKER_IOS_NEWS_ENROLLMENT", raising=False)
            assert await post(cookies[0], payload) == 404
            monkeypatch.setenv("WOKKER_IOS_NEWS_ENROLLMENT", "1")
            monkeypatch.delenv("WOKKER_IOS_NEWS_PILOT_LOGIN", raising=False)
            assert await post(cookies[0], payload) == 404
            monkeypatch.setenv("WOKKER_IOS_NEWS_PILOT_LOGIN", "Phone01")
            assert await post(cookies[0], payload, "https://elsewhere.test") == 403
            assert await post(None, payload) == 401
            assert await post(cookies[0][2:], payload) == 401
            assert await post(cookies[0], raw=b" " * 4097) == 413
            assert await post(cookies[0], dict(payload, consent=False)) == 400
            for i, scoped in [(2,"guest01"),(3,"fired01"),(4,"expired01")]:
                monkeypatch.setenv("WOKKER_IOS_NEWS_PILOT_LOGIN", scoped)
                assert await post(cookies[i], payload) == 401
            monkeypatch.setenv("WOKKER_IOS_NEWS_PILOT_LOGIN", "Phone01")
            assert news.public_key_for({"login":"PHONE01"})
            assert news.public_key_for({"login":"phone02"}) is None
            with connect() as conn, conn.cursor() as c:
                c.execute("INSERT INTO public.users(user_id,login,position) VALUES (9,'PHONE01','Сотрудник')")
            assert await post(cookies[0], payload) == 401
            with connect() as conn, conn.cursor() as c:
                c.execute("DELETE FROM public.users WHERE user_id = 9")
            assert await post(cookies[0], payload) == 204
            assert await post(cookies[0], _body()) == 204
            assert await post(cookies[5], _body("https://web.push.apple.com/other")) == 409
            assert await post(cookies[1], payload) == 401
            monkeypatch.setenv("WOKKER_IOS_NEWS_PILOT_LOGIN", "phone02")
            assert await post(cookies[1], payload) == 409
            assert await post(cookies[1], {"action": "unsubscribe"}) == 204
            with connect() as conn, conn.cursor() as c:
                c.execute("SELECT session_key FROM wokker_ios_news.subscriptions")
                assert c.fetchall() == [(keys[0],)]
                c.execute("DELETE FROM public.web_sessions WHERE token = %s", (keys[0],))
                c.execute("SELECT count(*) FROM wokker_ios_news.subscriptions")
                assert c.fetchone() == (0,)
            assert await post(cookies[0], payload) == 401
            assert await post(cookies[1], payload) == 204
            for _ in range(2):
                assert await post(cookies[1], {"action": "unsubscribe"}) == 204
    asyncio.run(scenario())
