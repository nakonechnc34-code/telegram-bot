import asyncio

from routes import wokker_native_manual_news_pilot as pilot
from utils import wokker_owner_news_server_test as server
from utils.wokker_fcm_direct_credentials import _SECRET_B64

NOW = 1_800_000_000


def armed(mode="send", expiry=NOW+600):
    return {pilot._SERVER_TEST: f"{mode}:adm01:7:{'a'*64}:{expiry}",
            "WOKKER_NATIVE_ANDROID_ENABLED": "1", "WOKKER_NATIVE_ANDROID_UPDATE_ENABLED": "1",
            "WOKKER_ANDROID_PUSH_ENROLL_ALL": "1", "WOKKER_NATIVE_ANDROID_ALL_STAFF": "1",
            "WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF": "1", _SECRET_B64: "synthetic-only"}


def test_manual_server_scope_is_fail_closed(monkeypatch):
    monkeypatch.setattr(pilot.time, "time", lambda: NOW)
    env = armed()
    scope = pilot.scope_from_env(env)
    assert (scope.login, scope.news_id, scope.installed, scope.project) == ("adm01", 7, 14, "wokker-62b62")
    assert not pilot.can_open(scope, {"login": "adm02", "is_super_admin": True})
    assert not pilot.can_open(scope, {"login": "adm01", "is_super_admin": False})
    assert not pilot.can_open(scope, {"login": "adm01", "is_super_admin": True, "position": "Тайный гость"})
    assert pilot.scope_from_env({}) is None
    assert pilot.scope_from_env(armed("check")) is None
    assert pilot.scope_from_env(armed(expiry=NOW)) is None
    assert pilot.scope_from_env(armed(expiry=NOW+901)) is None
    for conflict in ("WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED", "WOKKER_WORK_PUSH_STAFF_DELIVERY",
                     "WOKKER_WORK_PUSH_ENABLED", "WOKKER_NOTIFICATION_OUTBOX_NEWS",
                     "WOKKER_NOTIFICATION_OUTBOX_ORDERS", "WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS"):
        assert pilot.scope_from_env({**env, conflict: "1"}) is None
    assert pilot.scope_from_env({**env, "WOKKER_ANDROID_PUSH_ENROLL_ALL": "0"}) is None


def test_preflight_then_one_send_and_never_repeat(monkeypatch):
    monkeypatch.setattr(pilot.time, "time", lambda: NOW)
    device = pilot.Device(9, "test-session", "test-digest", "test-device")
    calls = []
    claimed = False

    def lookup(scope, *, expected=None, reserve=False):
        nonlocal claimed
        assert scope.installed == 14 and scope.news_id == 7
        if claimed:
            raise pilot.PilotBlocked("already_claimed_or_quota")
        calls.append("reserve" if reserve else "read")
        if reserve:
            assert device == expected
            claimed = True
        return device, pilot.BASE if reserve else None

    def access(project, expected_email, *, env):
        assert project == "wokker-62b62"
        assert expected_email.endswith("@wokker-62b62.iam.gserviceaccount.com")
        assert env[_SECRET_B64] == "synthetic-only"
        calls.append("access")
        return "mock-oauth"

    def read_notice(scope, session, uid, ident):
        assert (scope.mode, session, uid, ident) == ("send", device.session, device.user_id, pilot.BASE)
        calls.append("revalidated")
        return {"notice": str(ident), "target": "news"}

    def sender(project, token):
        assert project == "wokker-62b62" and token() == "mock-oauth"
        return lambda device_token, data: calls.append((device_token, data))

    deps = dict(lookup=lookup, get_token=access, read_notice=read_notice, make_sender=sender)
    assert server.run_owner_news_test(env=armed("check"), **deps) == "dry_run_ready"
    assert calls == ["read"] and not claimed
    calls.clear()
    assert server.run_owner_news_test(env=armed(), **deps) == "provider_accepted_not_delivery_proof"
    assert calls == ["read", "access", "reserve", "revalidated", ("test-device", {"kind": "work_event"})]
    calls.clear()
    assert server.run_owner_news_test(env=armed(), **deps) == "already_claimed_or_quota"
    assert not calls


def test_expired_after_claim_cannot_emit(monkeypatch):
    clock = [NOW]
    monkeypatch.setattr(pilot.time, "time", lambda: clock[0])
    device = pilot.Device(9, "a", "b", "c")

    def read_notice(*_):
        clock[0] = NOW+600
        return {"notice": str(pilot.BASE), "target": "news"}

    def sender(_p, _a):
        def forbidden(*_):
            raise AssertionError("must not emit")
        return forbidden

    assert server.run_owner_news_test(env=armed(), get_token=lambda *a, **k: "synthetic-access",
        lookup=lambda *_a, **kw: (device, pilot.BASE if kw else None),
        read_notice=read_notice, make_sender=sender) == "disabled_or_scope_mismatch"


def test_startup_is_off_without_arm():
    calls = []

    async def scenario():
        context = server.owner_news_test_context(env={}, run=lambda **_: calls.append(1))
        async with _cleanup(context(None)):
            assert not calls

    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def _cleanup(gen):
        await anext(gen)
        try:
            yield
        finally:
            await gen.aclose()

    asyncio.run(scenario())
    assert not calls
