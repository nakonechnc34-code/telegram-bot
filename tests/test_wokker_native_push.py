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
