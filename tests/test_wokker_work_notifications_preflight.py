import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiohttp import web

from utils.wokker_fcm_preflight import _FLAG, _LOG, _validate_only, firebase_preflight_context
from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES


async def run_context(env, key, verify):
    app = web.Application()
    app.cleanup_ctx.append(firebase_preflight_context(env=env, get_token=key, validate=verify))
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        tasks = [task for task in asyncio.all_tasks() if task.get_name() == "wokker-firebase-validate-only"]
        await asyncio.gather(*tasks)
    finally:
        await runner.cleanup()


@pytest.mark.parametrize("env", [
    {},
    {_FLAG: "0", "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64": "synthetic"},
    {_FLAG: "1"},
    {_FLAG: "1", "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64": "synthetic",
     "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON": ""},
    {**dict.fromkeys(_GATES, "1"), _FLAG: "1", "WOKKER_NOTIFICATION_OUTBOX_NEWS": "1",
     "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64": "synthetic"},
])
def test_preflight_leaves_off_and_dispatch_configurations_untouched(env):
    key, verify = Mock(), AsyncMock()
    asyncio.run(run_context(env, key, verify))
    key.assert_not_called()
    verify.assert_not_awaited()


@pytest.mark.parametrize("status,text", [(200,"validation accepted; nothing delivered"),
                                         (403,"Firebase rejected authorization"),
                                         (302,"Firebase validation rejected")])
def test_preflight_validates_once_and_logs_no_secret(status, text, caplog):
    token = "synthetic-sensitive-oauth-token"
    value = "synthetic-sensitive-secret"
    key = Mock(return_value=token)
    verify = AsyncMock(return_value=status)
    env = {_FLAG: "1", "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64": value}
    with caplog.at_level(logging.INFO, logger=_LOG.name):
        asyncio.run(run_context(env, key, verify))
    key.assert_called_once_with(
        "wokker-62b62", "wokker-pilot-push@wokker-62b62.iam.gserviceaccount.com",
        env={"WOKKER_FCM_DIRECT_KEY_ENABLED": "1", "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64": value},
    )
    verify.assert_awaited_once_with(token)
    assert text in caplog.text
    assert token not in caplog.text and value not in caplog.text
    assert "WOKKER_FCM_DIRECT_KEY_ENABLED" not in env


def test_preflight_invalid_key_exception_never_leaves_process(monkeypatch):
    # The full suite can change root logging filters. Assert the exact call,
    # including no exception argument or provider details, at the logger boundary.
    logger = Mock()
    monkeypatch.setattr("utils.wokker_fcm_preflight._LOG", logger)
    key = Mock(side_effect=RuntimeError("synthetic-secret-provider-detail"))
    verify = AsyncMock()
    asyncio.run(run_context({_FLAG: "1", "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64": "dummy"}, key, verify))
    verify.assert_not_awaited()
    logger.warning.assert_called_once_with("WOKKER Firebase preflight: OAuth failed")
    logger.info.assert_not_called()


def test_http_request_cannot_send_or_contain_real_recipient(monkeypatch):
    class Response:
        async def __aenter__(self):
            return SimpleNamespace(status=200)

        async def __aexit__(self, *_):
            pass

    post = Mock(return_value=Response())

    class Session:
        def __init__(self, *, timeout, trust_env):
            assert timeout.total == 7
            assert trust_env is False

        async def __aenter__(self):
            return SimpleNamespace(post=post)

        async def __aexit__(self, *_):
            pass

    monkeypatch.setattr("utils.wokker_fcm_preflight.aiohttp.ClientSession", Session)
    assert asyncio.run(_validate_only("synthetic")) == 200
    post.assert_called_once_with(
        "https://fcm.googleapis.com/v1/projects/wokker-62b62/messages:send",
        headers={"Authorization": "Bearer synthetic"},
        json={"validate_only": True, "message": {
            "topic": "wokker-connection-probe-do-not-subscribe", "data": {"kind": "connection_check"},
        }},
        allow_redirects=False,
    )
