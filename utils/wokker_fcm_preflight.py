"""Проверка доступа к Firebase при запуске, без доставки и без БД."""
import asyncio
import logging
import os

import aiohttp

from utils.wokker_fcm_direct_credentials import (
    _ENABLE, _SECRET, _SECRET_B64, _WOKKER_PROJECT, _WOKKER_SENDER,
    fresh_direct_fcm_token,
)
from utils.wokker_notification_aiohttp_lifecycle_draft import _sources

_FLAG = "WOKKER_FCM_VALIDATE_ONLY_ON_STARTUP"
_URL = f"https://fcm.googleapis.com/v1/projects/{_WOKKER_PROJECT}/messages:send"
_LOG = logging.getLogger(__name__)


async def _validate_only(token):
    async with aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=7), trust_env=False,
    ) as session:
        async with session.post(
            _URL,
            headers={"Authorization": f"Bearer {token}"},
            json={
                "validate_only": True,
                "message": {"topic": "wokker-connection-probe-do-not-subscribe",
                            "data": {"kind": "connection_check"}},
            },
            allow_redirects=False,
        ) as response:
            return response.status


def firebase_preflight_context(*, env=None, get_token=fresh_direct_fcm_token, validate=_validate_only):
    """Отдельная диагностика выключена, если рабочий отправщик включён."""
    env = os.environ if env is None else env

    async def preflight():
        if env.get(_FLAG) != "1" or _sources(env):
            return
        if not env.get(_SECRET_B64) or env.get(_SECRET) is not None:
            _LOG.warning("WOKKER Firebase preflight: secret missing or conflicting")
            return
        try:
            token = await asyncio.wait_for(asyncio.to_thread(
                get_token, _WOKKER_PROJECT, _WOKKER_SENDER,
                env={_ENABLE: "1", _SECRET_B64: env.get(_SECRET_B64)},
            ), timeout=12)
        except Exception:
            _LOG.warning("WOKKER Firebase preflight: OAuth failed")
            return
        if env.get(_FLAG) != "1" or _sources(env):
            return
        try:
            status = await asyncio.wait_for(validate(token), timeout=8)
        except Exception:
            _LOG.warning("WOKKER Firebase preflight: validation request failed")
            return
        finally:
            del token
        if status == 200:
            _LOG.info("WOKKER Firebase preflight: validation accepted; nothing delivered")
        elif status in (401, 403):
            _LOG.warning("WOKKER Firebase preflight: Firebase rejected authorization")
        else:
            _LOG.warning("WOKKER Firebase preflight: Firebase validation rejected")

    async def context(_app):
        if env.get(_FLAG) != "1" or _sources(env):
            yield
            return
        task = asyncio.create_task(preflight(), name="wokker-firebase-validate-only")
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return context
