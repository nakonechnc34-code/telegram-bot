import asyncio
from types import SimpleNamespace

from routes.portal_holiday import iphone_vitrine_policy, mobile_vitrine_policy


def test_native_pause_preserves_iphone_and_never_enables_a_disabled_master_switch(monkeypatch):
    async def probe():
        req = SimpleNamespace(host="wokkeruser.ru")
        import json
        async def values():
            return [json.loads((await handler(req)).body)["enabled"]
                    for handler in (mobile_vitrine_policy, iphone_vitrine_policy)]
        monkeypatch.setenv("WOKKER_MOBILE_VITRINE_ENABLED", "1")
        monkeypatch.delenv("WOKKER_ANDROID_VITRINE_PAUSED", raising=False)
        assert await values() == [True, True]
        monkeypatch.setenv("WOKKER_ANDROID_VITRINE_PAUSED", "1")
        assert await values() == [False, True]
        monkeypatch.setenv("WOKKER_MOBILE_VITRINE_ENABLED", "0")
        assert await values() == [False, False]
    asyncio.run(probe())
