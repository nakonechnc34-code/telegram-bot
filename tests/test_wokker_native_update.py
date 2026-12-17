import asyncio
import hashlib
import json
import time

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import wokker_native as native
from routes import wokker_native_update as updater
from utils.wokker_native_token import issue, session_key, TTL_SECONDS


def test_update_feed_reauthorizes_each_read_and_fails_closed(monkeypatch, tmp_path):
    secret = bytes.fromhex("aa" * 32)
    now = int(time.time())
    leader = issue(now)
    employee = issue(now)
    expired = issue(now - TTL_SECONDS - 2)
    sessions = {session_key(leader, secret, now): 41, session_key(employee, secret, now): 42}
    accounts = {
        41: {"user_id": 41, "login": "dem01", "full_name": "Демо", "position": "Повар", "is_fired": False},
        42: {"user_id": 42, "login": "dem02", "full_name": "Демо 2", "position": "Повар", "is_fired": False},
    }

    async def immediate(f, *args):
        return f(*args)

    monkeypatch.setattr(native, "_run", immediate)
    monkeypatch.setattr(native, "_sync_get_session_user", sessions.get)
    monkeypatch.setattr(native, "_sync_get_user", accounts.get)
    host = {"Host": "wokkeruser.ru"}
    auth = {**host, "Authorization": "Bearer " + leader}
    employee_auth = {**host, "Authorization": "Bearer " + employee}
    apk_bytes = b"z" * 3_375_088  # Synthetic bytes, size of the Firebase release candidate.
    manifest = {"packageName": "ru.wokker.nativepilot", "versionCode": 12,
                "size": len(apk_bytes), "sha256": hashlib.sha256(apk_bytes).hexdigest()}
    manifest_path = tmp_path / "latest.json"
    apk_path = tmp_path / "wokker-12.apk"
    # A writable metadata file is never authoritative.
    manifest_path.write_text(json.dumps({**manifest, "sha256": "0" * 64}), encoding="utf-8")
    apk_path.write_bytes(apk_bytes)
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_SESSION_SECRET", secret.hex())
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ENABLED", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF", "1")
    monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_DIR", str(tmp_path))
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_UPDATE_ENABLED", raising=False)
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", raising=False)
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", raising=False)
    monkeypatch.delenv("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF", raising=False)
    path = native.PREFIX + "/updates"

    async def run():
        app = web.Application()
        native.register_wokker_native(app)
        async with TestClient(TestServer(app)) as c:
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_ENABLED", "1")
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", "*")
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", "dem01")
            assert (await c.get(path + "/latest", headers={**auth, "Host": "localhost"})).status == 404
            for suffix in ("/latest", "/apk/12"):
                assert (await c.get(path + suffix, headers=host)).status == 401
                assert (await c.get(path + suffix, headers={**host, "Authorization": "Bearer " + expired})).status == 401
                assert (await c.get(path + suffix, headers={**host, "Authorization": "Bearer " + ("x" * 80)})).status == 401
                assert (await c.get(path + suffix, headers=employee_auth)).status == 403
            assert (await c.head(path + "/latest", headers=auth)).status == 405
            assert (await c.post(path + "/latest", headers=auth)).status == 405
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", "12:" + ("0" * 64))
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            assert (await c.get(path + "/apk/12", headers=auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", "12:" + manifest["sha256"])
            response = await c.get(path + "/latest", headers=auth)
            assert response.status == 200 and await response.json() == manifest
            assert response.headers["Cache-Control"] == "private, no-store"
            assert (await c.get(path + "/apk/012", headers=auth)).status == 404
            assert (await c.get(path + "/apk/11", headers=auth)).status == 404
            response = await c.get(path + "/apk/12", headers=auth)
            assert response.status == 200 and await response.read() == apk_bytes
            assert response.headers["Content-Type"] == "application/vnd.android.package-archive"
            assert response.headers["Cache-Control"] == "private, no-store"
            assert response.headers["Content-Length"] == str(len(apk_bytes))
            # The separate explicit gate widens only this feed. A truthy
            # noncanonical value is not authorization.
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF", "true")
            assert (await c.get(path + "/apk/12", headers=employee_auth)).status == 403
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF", "1")
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_ENABLED", "0")
            assert (await c.get(path + "/latest", headers=employee_auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_ENABLED", "1")
            monkeypatch.delenv("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS")
            for suffix in ("/latest", "/apk/12"):
                assert (await c.get(path + suffix, headers=host)).status == 401
                assert (await c.get(path + suffix, headers={**auth, "Host": "localhost"})).status == 404
            response = await c.get(path + "/latest", headers=employee_auth)
            assert response.status == 200 and await response.json() == manifest
            response = await c.get(path + "/apk/12", headers=employee_auth)
            assert response.status == 200 and await response.read() == apk_bytes
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", "12:" + ("0" * 64))
            assert (await c.get(path + "/apk/12", headers=employee_auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", "12:" + manifest["sha256"])
            assert (await c.get(path + "/apk/11", headers=employee_auth)).status == 404
            accounts[42]["is_fired"] = True
            assert (await c.get(path + "/apk/12", headers=employee_auth)).status == 401
            accounts[42]["is_fired"] = False
            accounts[42]["position"] = "Тайный гость"
            assert (await c.get(path + "/latest", headers=employee_auth)).status == 401
            accounts[42]["position"] = "Повар"
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF", "0")
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_PILOT_LOGINS", "dem01")
            assert (await c.get(path + "/apk/12", headers=employee_auth)).status == 401
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_ALL_STAFF", "1")
            revoked = session_key(employee, secret, now)
            sessions.pop(revoked)
            assert (await c.get(path + "/latest", headers=employee_auth)).status == 401
            sessions[revoked] = 42
            monkeypatch.delenv("WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF")
            assert (await c.get(path + "/latest", headers=employee_auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", "dem02")
            assert (await c.get(path + "/apk/12", headers=auth)).status == 403
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_LOGINS", "dem01")
            accounts[41]["is_fired"] = True
            assert (await c.get(path + "/apk/12", headers=auth)).status == 401
            accounts[41]["is_fired"] = False
            apk_path.write_bytes(b"x" * len(apk_bytes))
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            assert (await c.get(path + "/apk/12", headers=auth)).status == 404
            apk_path.write_bytes(apk_bytes)
            read = updater._read_verified
            def swap_after_verification(*args):
                snapshot = read(*args)
                apk_path.write_bytes(b"x" * len(apk_bytes))
                return snapshot
            with monkeypatch.context() as local:
                local.setattr(updater, "_read_verified", swap_after_verification)
                response = await c.get(path + "/apk/12", headers=auth)
                assert response.status == 200 and await response.read() == apk_bytes
            assert (await c.get(path + "/apk/12", headers=auth)).status == 404
            # A matching pin must still not allow an APK larger than 4 MiB.
            exact_limit = b"y" * (4 * 1024 * 1024)
            apk_path.write_bytes(exact_limit)
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN",
                               "12:" + hashlib.sha256(exact_limit).hexdigest())
            response = await c.get(path + "/apk/12", headers=auth)
            assert response.status == 200 and await response.read() == exact_limit
            oversized = exact_limit + b"x"
            apk_path.write_bytes(oversized)
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN",
                               "12:" + hashlib.sha256(oversized).hexdigest())
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            assert (await c.get(path + "/apk/12", headers=auth)).status == 404
            monkeypatch.setenv("WOKKER_NATIVE_ANDROID_UPDATE_PIN", "12:" + manifest["sha256"])
            apk_path.write_bytes(b"wrong size")
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            assert (await c.get(path + "/apk/12", headers=auth)).status == 404
            apk_path.unlink()
            target = tmp_path / "other-file"
            target.write_bytes(apk_bytes)
            apk_path.symlink_to(target)
            assert (await c.get(path + "/apk/12", headers=auth)).status == 404
            apk_path.unlink()
            assert (await c.get(path + "/latest", headers=auth)).status == 404
            sessions.clear()
            assert (await c.get(path + "/apk/12", headers=auth)).status == 401

    asyncio.run(run())
