import asyncio
import hashlib
import time

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import wokker_native as native, wokker_native_push as push
from utils.wokker_native_token import issue, session_key, TTL_SECONDS


def test_registration_only_active_opted_in_pilot(monkeypatch):
    now = int(time.time())
    secret = bytes.fromhex("aa" * 32)
    pilot, ordinary, guest = (issue(now) for _ in range(3))
    pilot_key = session_key(pilot, secret, now)
    sessions = {pilot_key: 41, session_key(ordinary, secret, now): 42,
                session_key(guest, secret, now): 43}
    users = {
        41: {"user_id": 41, "login": "dem01", "position": "Повар", "is_fired": False},
        42: {"user_id": 42, "login": "dem02", "position": "Повар", "is_fired": False},
        43: {"user_id": 43, "login": "dem03", "position": "Тайный гость", "is_fired": False},
    }
    saved, revoked = [], []
    fcm = "test_registration_token:1234567890"

    async def immediate(f, *args):
        return f(*args)

    monkeypatch.setattr(native, "_run", immediate)
    monkeypatch.setattr(native, "_sync_get_session_user", sessions.get)
    monkeypatch.setattr(native, "_sync_get_user", users.get)
    monkeypatch.setattr(push, "register", lambda *args: saved.append(args) or True)
    monkeypatch.setattr(push, "revoke", revoked.append)
    monkeypatch.setattr(push, "active_registration", lambda key, uid: uid == 41 and bool(saved) and key not in revoked)
    for k in ("ENABLED", "ALL_STAFF", "UPDATE_ENABLED", "UPDATE_ALL_STAFF"):
        monkeypatch.setenv("WOKKER_NATIVE_ANDROID_" + k, "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", secret.hex())
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED", "0")
    monkeypatch.delenv("WOKKER_ANDROID_PUSH_ENROLL_ALL", raising=False)

    def headers(token):
        return {"Host": "wokkeruser.ru", "Authorization": "Bearer " + token}

    async def calls():
        app = web.Application()
        native.register_wokker_native(app)
        path = native.PREFIX + "/updates/push"
        async with TestClient(TestServer(app)) as client:
            payload = {"token": fcm, "versionCode": 7}
            assert (await client.post(path, headers=headers(pilot), json=payload)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED", "1")
            assert (await client.post(path, headers=headers(pilot), json=payload)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS", "dem01,dem03")
            assert (await client.post(path, headers=headers(ordinary), json=payload)).status == 403
            assert (await client.post(path, headers=headers(guest), json=payload)).status == 401
            assert (await client.post(path, headers=headers(pilot), json=dict(payload, url="https://invalid"))).status == 400
            assert (await client.post(path, headers=headers(pilot), json=dict(payload, versionCode=True))).status == 400
            assert (await client.get(path, headers=headers(pilot))).status == 403
            assert (await client.post(path, headers=headers(pilot), json=payload)).status == 200
            assert (await client.get(path, headers=headers(pilot))).status == 200
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS", "dem03")
            assert (await client.get(path, headers=headers(pilot))).status == 403
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS", "dem01,dem03")
            assert saved == [(pilot_key, 41, now + TTL_SECONDS, fcm, 7)]
            assert (await client.delete(path, headers=headers(pilot))).status == 200
            assert revoked == [pilot_key]
            assert (await client.get(path, headers=headers(pilot))).status == 403
            del sessions[pilot_key]
            assert (await client.post(path, headers=headers(pilot), json=payload)).status == 401

    asyncio.run(calls())


def test_fixture_uses_only_pinned_newer_release_and_data_only_hint(monkeypatch, tmp_path):
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_DIR", str(tmp_path))
    data = b"synthetic release"
    apk = tmp_path / "wokker-8.apk"
    apk.write_bytes(data)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", "8:" + hashlib.sha256(data).hexdigest())
    already, delivered = set(), []

    def reserve(key, _uid, version):
        if (key, version) in already:
            return None
        already.add((key, version))
        return "test-token"

    def run():
        return push.dispatch_fixture(
            lambda token, data: delivered.append((token, data)), lambda uid: uid == 41,
            list_devices=lambda: [("valid-session", 41), ("revoked-session", 42)], reserve=reserve
        )

    assert run() == 1
    assert run() == 0
    assert delivered == [("test-token", {"kind": "android_release"})]
    apk.write_bytes(b"tampered")
    assert push.pinned_release() is None and run() == 0


def test_open_enrollment_requires_active_android_session_and_explicit_consent(monkeypatch):
    now = int(time.time())
    secret = bytes.fromhex("bb" * 32)
    accounts = {
        11: {"user_id": 11, "login": "tst11", "position": "Повар", "is_fired": False},
        12: {"user_id": 12, "login": "tst12", "position": "Управляющий смены", "is_fired": False},
        13: {"user_id": 13, "login": "tst13", "position": "Повар", "is_fired": True},
        14: {"user_id": 14, "login": "tst14", "position": "Тайный гость", "is_fired": False},
    }
    tokens = {uid: issue(now) for uid in accounts}
    keys = {uid: session_key(token, secret, now) for uid, token in tokens.items()}
    sessions = {key: uid for uid, key in keys.items()}
    registrations = {}
    seen = []

    async def immediate(f, *args):
        return f(*args)

    def enroll(key, uid, expires, token, installed, consent):
        seen.append((uid, installed, consent))
        registrations[key] = uid
        return True

    monkeypatch.setattr(native, "_run", immediate)
    monkeypatch.setattr(native, "_sync_get_session_user", sessions.get)
    monkeypatch.setattr(native, "_sync_get_user", accounts.get)
    monkeypatch.setattr(push, "register", enroll)
    monkeypatch.setattr(push, "revoke", lambda key: registrations.pop(key, None))
    monkeypatch.setattr(push, "active_registration", lambda key, uid: registrations.get(key) == uid)
    for k in ("ENABLED", "ALL_STAFF", "UPDATE_ENABLED", "UPDATE_ALL_STAFF"):
        monkeypatch.setenv("WOKKER_NATIVE_ANDROID_" + k, "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", secret.hex())
    for k in ("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED", "WOKKER_WORK_PUSH_ENABLED",
              "WOKKER_WORK_PUSH_STAFF_DELIVERY", "WOKKER_NOTIFICATION_OUTBOX_NEWS",
              "WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_ENABLED"):
        monkeypatch.setenv(k, "0")
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS", raising=False)
    monkeypatch.setenv("WOKKER_ANDROID_PUSH_ENROLL_ALL", "1")

    def headers(uid, host="wokkeruser.ru"):
        return {"Host": host, "Authorization": "Bearer " + tokens[uid]}

    async def calls():
        app = web.Application()
        native.register_wokker_native(app)
        path = native.PREFIX + "/updates/push"
        async with TestClient(TestServer(app)) as client:
            base = {"token": "synthetic_registration_token:123456", "versionCode": 14}
            assert (await client.post(path, headers=headers(11), json=base)).status == 400
            assert (await client.post(path, headers=headers(11), json=dict(base, workConsent=False))).status == 400
            payload = dict(base, workConsent=True)
            assert (await client.post(path, headers=headers(11, "example.org"), json=payload)).status == 404
            assert (await client.post(path, headers={"Host": "wokkeruser.ru"}, json=payload)).status == 401
            for uid in (13, 14):
                assert (await client.post(path, headers=headers(uid), json=payload)).status == 401
            for uid in (11, 12):
                assert (await client.post(path, headers=headers(uid), json=payload)).status == 200
                assert (await client.get(path, headers=headers(uid))).status == 200
            assert seen == [(11, 14, True), (12, 14, True)]
            assert (await client.get(path + "/work", headers=headers(11))).status == 404
            assert (await client.delete(path, headers=headers(11))).status == 200
            assert (await client.get(path, headers=headers(11))).status == 403
            assert (await client.get(path, headers=headers(12))).status == 200
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF", "0")
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", "tst11")
            assert (await client.get(path, headers=headers(12))).status == 403
            del sessions[keys[12]]
            assert (await client.get(path, headers=headers(12))).status == 401
            monkeypatch.setenv("WOKKER_ANDROID_PUSH_ENROLL_ALL", "0")
            assert (await client.post(path, headers=headers(11), json=payload)).status == 404
    asyncio.run(calls())
