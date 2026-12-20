"""One explicitly armed server-to-one-device News test; off by default."""
import asyncio
import logging
import os

from routes import wokker_native_manual_news_pilot as pilot
from utils.wokker_fcm_direct_credentials import (
    _ENABLE, _SECRET, _SECRET_B64, _WOKKER_PROJECT, _WOKKER_SENDER,
    fresh_direct_fcm_token,
)
from utils.wokker_fcm_transport import build_manual_work_pilot_sender
from utils.wokker_manual_news_pilot_once import execute

_LOG = logging.getLogger(__name__)


def run_owner_news_test(*, env, get_token=fresh_direct_fcm_token,
                        lookup=pilot.lookup, read_notice=pilot.read_notice,
                        make_sender=build_manual_work_pilot_sender):
    scope = pilot.server_test_scope(env)
    if scope is None:
        return "disabled_or_invalid"
    send = scope.mode == "send"

    def direct_token():
        if scope.project != _WOKKER_PROJECT or not env.get(_SECRET_B64) or env.get(_SECRET) is not None:
            raise pilot.PilotBlocked("sender_credential_missing_or_conflicting")
        return get_token(_WOKKER_PROJECT, _WOKKER_SENDER,
                         env={_ENABLE: "1", _SECRET_B64: env[_SECRET_B64]})

    def guarded_sender(project, token_supplier):
        send_hint = make_sender(project, token_supplier)

        def send_once(token, data):
            if pilot.server_test_scope(env) != scope:
                raise pilot.PilotBlocked("disabled_or_scope_mismatch")
            return send_hint(token, data)

        return send_once

    try:
        # execute rechecks the exact scope before reserving and again before emission.
        # The existing durable receipt locks the owner/device, prevents duplicate
        # emissions across restarts, and allows only the reviewed News item to open.
        return execute(scope, send, current=lambda: pilot.server_test_scope(env),
                       lookup=lookup, read_notice=read_notice, get_access_token=direct_token,
                       make_sender=guarded_sender)
    except pilot.PilotBlocked as exc:
        # Only known constant policy codes can leave this boundary.
        reason = str(exc)
        if reason in {
            "disabled_or_scope_mismatch", "sender_credential_missing_or_conflicting",
            "owner_missing_or_ineligible", "device_missing_or_ambiguous", "requires_explicit_v14_work_consent",
            "news_not_currently_allowed", "reviewed_news_changed_or_unavailable",
            "already_claimed_or_quota", "current_device_changed", "receipt_no_longer_authorized",
        }:
            return reason
        return "blocked"
    except Exception:
        return "not_confirmed_no_automatic_retry"


def owner_news_test_context(*, env=None, run=run_owner_news_test):
    env = os.environ if env is None else env

    async def context(_app):
        if not env.get(pilot._SERVER_TEST):
            yield
            return

        async def once():
            outcome = await asyncio.to_thread(run, env=env)
            _LOG.info("WOKKER single owner News test: %s", outcome)

        task = asyncio.create_task(once(), name="wokker-single-owner-news-test")
        try:
            yield
        finally:
            # No cancellation/retry of the synchronous network attempt, to avoid
            # losing the one-shot result or retrying an ambiguous send.
            await asyncio.gather(task, return_exceptions=True)

    return context
