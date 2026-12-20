"""Run only with the designated isolated PostgreSQL and exact prerequisite DDL."""
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import psycopg2
import pytest

from utils.ios_news_delivery import deliver_one


BASE = Path(__file__).resolve().parents[2] / "docs" / "sql"
DSN = "postgresql://test@127.0.0.1:55491/ios_news_claim_test"
pytestmark = pytest.mark.skipif(os.getenv("WOKKER_IOS_NEWS_CLAIM_LOCAL") != "1",
                                reason="isolated PostgreSQL fixture not running")


@contextmanager
def tx(role=None):
    con = psycopg2.connect(DSN)
    try:
        with con:
            if role:
                with con.cursor() as c:
                    c.execute("SET LOCAL ROLE fixture_sender")
            yield con
    finally:
        con.close()


def run(sql, args=None, *, literal_file=False, role=None):
    with tx(role) as con, con.cursor() as c:
        c.execute(sql, args)
        if c.description and not literal_file:
            return c.fetchall()


@pytest.fixture(scope="module", autouse=True)
def schema():
    run("""
    CREATE TABLE public.users(user_id bigint PRIMARY KEY,position text,is_fired boolean DEFAULT false,
      is_super_admin boolean DEFAULT false, login text UNIQUE);
    CREATE TABLE public.web_sessions(
        token TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
        last_used_at timestamptz NOT NULL DEFAULT now());
    CREATE TABLE public.news(
        id serial PRIMARY KEY, title text NOT NULL, body text, image_url text, restaurant_key text,
        status text NOT NULL DEFAULT 'pending', created_at timestamptz NOT NULL DEFAULT now());
    """)
    for filename in ("wokker-ios-news-subscription-draft.sql",
                     "wokker-ios-news-publications-draft.sql", "wokker-ios-news-claim-draft.sql"):
        run((BASE / filename).read_text(), literal_file=True)
    run("""
    CREATE ROLE fixture_sender;
    GRANT USAGE ON SCHEMA wokker_ios_news_queue TO fixture_sender;
    GRANT EXECUTE ON FUNCTION wokker_ios_news_queue.claim_news(integer,bigint),
        wokker_ios_news_queue.candidates(integer,bigint) TO fixture_sender;
    """)


@pytest.fixture(autouse=True)
def clean_state(schema):
    run("""
        TRUNCATE public.news, public.users, wokker_ios_news_queue.activation,
          wokker_ios_news_queue.attempts CASCADE;
        INSERT INTO wokker_ios_news_queue.activation(starts_at,ends_at) VALUES
          (clock_timestamp()-interval '1 minute',clock_timestamp()+interval '1 hour');
    """)


def enrol(uid, position="Сотрудник", suffix="a"):
    token = f"synthetic-session-{uid}-{suffix}"
    run("""INSERT INTO users(user_id,position) VALUES (%s,%s) ON CONFLICT DO NOTHING;
           INSERT INTO web_sessions(token,user_id) VALUES (%s,%s);
           INSERT INTO wokker_ios_news.subscriptions(session_key,endpoint,p256dh,auth)
           VALUES (%s,%s,repeat('A',87),repeat('B',22));""",
        (uid, position, token, uid, token, f"https://web.push.apple.com/{uid}-{suffix}"))
    return token


def publish(id=1):
    run("INSERT INTO news(id,title,status) VALUES(%s,'fixture','published')", (id,))


def claim(news=1, uid=1):
    return run("SELECT * FROM wokker_ios_news_queue.claim_news(%s,%s)", (news, uid), role=True)


def test_one_confirmed_call_after_commit_even_with_two_devices():
    enrol(1)
    enrol(1, suffix="b")
    publish()
    seen = []

    def transmit(endpoint, *keys):
        # A different database connection can already observe the fenced attempt.
        assert run("SELECT news_id,user_id FROM wokker_ios_news_queue.attempts") == [(1, 1)]
        seen.append((endpoint, len(keys)))
        return "mock-accepted"

    assert deliver_one(lambda: tx(role=True), transmit) == ((1,1), "mock-accepted")
    assert len(seen) == 1
    assert deliver_one(lambda: tx(role=True), transmit) == (None,None)
    assert claim() == []


@pytest.mark.parametrize("mutation", [
    "DELETE FROM web_sessions",
    "UPDATE web_sessions SET last_used_at=now()-interval '40 days'",
    "DELETE FROM wokker_ios_news.subscriptions",
    "UPDATE users SET is_fired=true",
    "UPDATE users SET position=U&'ТАЙНЫЙ\\00A0\\2003ГОСТЬ'",
    "UPDATE news SET status='draft'",
    "UPDATE news SET restaurant_key='restaurant-a'",
    "UPDATE wokker_ios_news_queue.publications SET queued_at=now()-interval '16 minutes'",
    "DELETE FROM wokker_ios_news_queue.activation",
    "UPDATE wokker_ios_news.subscriptions SET endpoint='https://web.push.apple.com/changed'",
])
def test_previously_eligible_candidate_is_rechecked(mutation):
    enrol(1)
    publish()
    assert run("SELECT * FROM wokker_ios_news_queue.candidates(0,0)", role=True) == [(1,1)]
    run(mutation)
    assert claim() == []
    assert run("SELECT count(*) FROM wokker_ios_news_queue.attempts") == [(0,)]


def test_late_subscriber_cannot_backdate_optin():
    publish()
    enrol(1)
    # Even a clock change cannot make a later consent visible in the capture snapshot.
    run("ALTER TABLE wokker_ios_news.subscriptions DISABLE TRIGGER wokker_ios_news_consent_generation;"
        "UPDATE wokker_ios_news.subscriptions SET consented_at=now()-interval '2 hours';"
        "ALTER TABLE wokker_ios_news.subscriptions ENABLE TRIGGER wokker_ios_news_consent_generation;")
    assert claim() == []


def test_same_registration_does_not_change_consent_generation():
    token = enrol(1)
    publish()
    run("UPDATE wokker_ios_news.subscriptions SET consented_at=now() WHERE session_key=%s", (token,))
    assert len(claim()) == 1


def test_one_fence_under_two_workers():
    enrol(1)
    publish()
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = [f.result(timeout=3) for f in [pool.submit(claim), pool.submit(claim)]]
    assert len(a) + len(b) == 1


def test_role_cannot_get_raw_subscription_or_forge_fence():
    enrol(1)
    publish()
    for stmt in ("SELECT * FROM wokker_ios_news.subscriptions",
                 "INSERT INTO wokker_ios_news_queue.attempts(news_id,user_id) VALUES (1,1)",
                 "UPDATE wokker_ios_news_queue.activation SET ends_at=now()"):
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            run(stmt, role=True)


def test_commit_error_blocks_http_and_rolls_back():
    enrol(1)
    publish()
    calls = 0

    @contextmanager
    def uncertain():
        nonlocal calls
        calls += 1
        with tx(role=True) as conn:
            yield conn
            if calls == 2:
                raise RuntimeError("synthetic commit failure")

    transmit = Mock()
    with pytest.raises(RuntimeError, match="commit"):
        deliver_one(uncertain, transmit)
    transmit.assert_not_called()
    assert run("SELECT count(*) FROM wokker_ios_news_queue.attempts") == [(0,)]


def test_database_claim_to_real_webpush_packet_with_fake_provider():
    import base64

    import http_ece
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    from utils.ios_news_transport import Outcome, build_vapid, send_once

    def b64(data):
        return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")

    def pub(key):
        return b64(key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))

    device = ec.generate_private_key(ec.SECP256R1())
    server = ec.generate_private_key(ec.SECP256R1())
    secret = b"fixture-auth-key"
    session = enrol(1)
    run("UPDATE wokker_ios_news.subscriptions SET p256dh=%s,auth=%s WHERE session_key=%s",
        (pub(device),b64(secret),session))
    publish()
    signer = build_vapid(server.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
        pub(server),"mailto:fixture@example.test")
    assert signer is not None

    class Provider:
        def request(self, method, url, **options):
            assert (method,url) == ("POST","https://web.push.apple.com/1-a")
            assert run("SELECT count(*) FROM wokker_ios_news_queue.attempts") == [(1,)]
            assert http_ece.decrypt(options["body"], private_key=device, auth_secret=secret,
                                    version="aes128gcm") == b'{"kind":"wokker.ios.news.v1"}'
            response = Mock()
            response.status = 201
            return response

    def send(*target):
        return send_once(Provider(), signer, "mailto:fixture@example.test", *target)

    assert deliver_one(lambda: tx(role=True), send) == ((1,1), Outcome.ACCEPTED)


def test_current_portal_role_rules_are_not_widened_in_sql():
    from utils.portal_staff_orders_policy import staff_module_allowed

    for role in ["Сотрудник","Управляющий сменой","Территориальный управляющий","HR-специалист",
                 "Руководитель проекта","Повар холодного цеха","ТАЙНЫЙ\u00a0\u2003ГОСТЬ",None]:
        for fired in (False,True):
            expected = not fired and staff_module_allowed({"position":role})
            assert run("SELECT wokker_ios_news_queue.staff_can_read(%s,%s)", (role,fired)) == [(expected,)]


def test_lost_commit_ack_is_not_replayed():
    enrol(1)
    publish()
    calls = 0

    @contextmanager
    def uncertain():
        nonlocal calls
        calls += 1
        with tx(role=True) as conn:
            yield conn
        if calls == 2:
            raise RuntimeError("synthetic acknowledgment lost after commit")

    transmit = Mock()
    with pytest.raises(RuntimeError, match="acknowledgment"):
        deliver_one(uncertain, transmit)
    assert run("SELECT count(*) FROM wokker_ios_news_queue.attempts") == [(1,)]
    assert deliver_one(lambda: tx(role=True), transmit) == (None,None)
    transmit.assert_not_called()


def test_http_subscription_to_real_admin_publication_and_provider_stub(monkeypatch):
    """Actual aiohttp routes, isolated DB, synthetic sign-in and fake Apple."""
    import asyncio
    import base64
    import sys
    import types
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    import http_ece

    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setenv("ADMIN_PASSWORD", "synthetic-only-password")
    from routes import content, portal_ios_news as enrollment, portal_session as portal
    from utils.ios_news_transport import Outcome
    from utils.ios_news_delivery import deliver_if_configured
    # Match the serializer installed by app.py without starting unrelated services.
    import json
    from datetime import date
    original_response = web.json_response
    def date_json(obj):
        if isinstance(obj, date):
            return obj.isoformat()
        raise TypeError("not a JSON value")
    def fixture_response(data=None, *args, **kwargs):
        kwargs.setdefault("dumps", lambda value: json.dumps(value,default=date_json))
        return original_response(data,*args,**kwargs)
    monkeypatch.setattr(web,"json_response",fixture_response)

    # Fixtures bypass admin sign-in and provide the rollout gate only; both
    # actual production handler functions, SQL writes and commits are exercised.
    async def admin(_):
        return {"user_id":99,"is_super_admin":True,"position":"Руководитель проекта"}, None

    secret = bytes.fromhex("60" * 32)
    employee_cookie = "m." + "a" * 43
    guest_cookie = "m." + "b" * 43
    disposable = "m." + "c" * 43
    keys = [portal._session_db_key(cookie, secret) for cookie in
            (employee_cookie,guest_cookie,disposable)]
    def pub(key):
        raw = key.public_key().public_bytes(serialization.Encoding.X962,
                                           serialization.PublicFormat.UncompressedPoint)
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    server, device = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    auth = b"fixture-auth-key"
    private = server.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                   serialization.NoEncryption())
    subject = "mailto:fixture@example.test"
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", secret.hex())
    monkeypatch.setenv("WOKKER_IOS_NEWS_ENROLLMENT", "1")
    monkeypatch.setenv("WOKKER_IOS_NEWS_PUBLIC_KEY", pub(server))
    monkeypatch.setitem(sys.modules,"routes.portal_pilot",types.SimpleNamespace(primary_enabled=lambda r: True))
    monkeypatch.setattr(content, "get_admin_user", admin)
    monkeypatch.setattr(content, "news_outbox_enabled", lambda: False)
    monkeypatch.setattr(content, "get_conn", tx)
    monkeypatch.setattr(enrollment, "get_conn", tx)

    run("""
    ALTER TABLE public.news ADD COLUMN IF NOT EXISTS author_id bigint,
      ADD COLUMN IF NOT EXISTS level text, ADD COLUMN IF NOT EXISTS publish_at timestamptz;
    INSERT INTO public.users(user_id,position,login) VALUES
        (10,'Сотрудник','phone01'),(20,'Тайный гость','guest01'),(30,'Сотрудник','phone02');
    INSERT INTO public.web_sessions(token,user_id) VALUES (%s,10),(%s,20),(%s,30);
    """,tuple(keys))

    asked=[]
    class AppleStub:
        def request(self, method, url, **options):
            assert (method,url) == ("POST","https://web.push.apple.com/integration-10")
            assert run("SELECT count(*) FROM wokker_ios_news_queue.attempts") == [(1,)]
            payload=http_ece.decrypt(options["body"],private_key=device,auth_secret=auth,version="aes128gcm")
            asked.append(payload)
            response=Mock()
            response.status=201
            return response

    env_enabled = {
        "WOKKER_IOS_NEWS_ENROLLMENT":"1", "WOKKER_IOS_NEWS_SENDER":"1",
        "WOKKER_IOS_NEWS_PUBLIC_KEY":pub(server),
        "WOKKER_IOS_NEWS_PRIVATE_PEM":private.decode("ascii"),
        "WOKKER_IOS_NEWS_VAPID_SUBJECT":subject,
    }
    class ClosableStub(AppleStub):
        def clear(self): pass

    def send(env):
        return deliver_if_configured(lambda:tx(role=True),env,pool_factory=ClosableStub)

    async def scenario():
        app=web.Application()
        enrollment.register(app)
        app.add_routes(content.routes)
        async with TestClient(TestServer(app)) as client:
            async def register(cookie, suffix, *, action="subscribe"):
                data={"action":action}
                if action=="subscribe":
                    data.update(consent=True,subscription={"endpoint":"https://web.push.apple.com/integration-"+suffix,
                        "keys":{"p256dh":pub(device),"auth":base64.urlsafe_b64encode(auth).decode().rstrip("=")}})
                headers={"Host":portal.PORTAL_HOST,"Origin":portal.PORTAL_ORIGIN,
                         "Cookie":f"{portal.PORTAL_COOKIE_NAME}={cookie}"}
                return (await client.post(enrollment.PATH,headers=headers,json=data)).status

            monkeypatch.setenv("WOKKER_IOS_NEWS_PILOT_LOGIN", "phone01")
            assert await register(employee_cookie,"10") == 204
            assert await register(guest_cookie,"20") == 401
            assert await register(disposable,"30") == 401
            monkeypatch.setenv("WOKKER_IOS_NEWS_PILOT_LOGIN", "phone02")
            assert await register(disposable,"30") == 204
            monkeypatch.setenv("WOKKER_IOS_NEWS_ENROLLMENT", "0")
            assert await register(disposable,"30",action="unsubscribe") == 204
            assert await register(disposable,"30") == 404
            monkeypatch.setenv("WOKKER_IOS_NEWS_ENROLLMENT", "1")

            local=await client.post("/api/admin/news/create",json={
                "title":"Internal fixture","body":"Local fixture","restaurant_key":"z-test"})
            assert local.status == 200 and (await local.json())["item"]["status"]=="published"
            fail=await client.post("/api/admin/news/create",json={"title":"incomplete"})
            assert fail.status==400
            global_item=await client.post("/api/admin/news/create",json={
                "title":"Confidential fixture headline","body":"Synthetic global news"})
            assert global_item.status==200
            news_id=(await global_item.json())["item"]["id"]
            for scenario in (
                dict(env_enabled,WOKKER_IOS_NEWS_SENDER="0"),
                dict(env_enabled,WOKKER_IOS_NEWS_ENROLLMENT="0"),
                dict(env_enabled,WOKKER_IOS_NEWS_PUBLIC_KEY=pub(device)),
            ):
                assert await asyncio.to_thread(send,scenario) == (None,None)
                assert run("SELECT count(*) FROM wokker_ios_news_queue.attempts") == [(0,)]
            assert await asyncio.to_thread(send,env_enabled) == ((news_id,10),Outcome.ACCEPTED)
            assert await asyncio.to_thread(send,env_enabled) == (None,None)
            assert asked==[b'{"kind":"wokker.ios.news.v1"}']
    asyncio.run(scenario())
