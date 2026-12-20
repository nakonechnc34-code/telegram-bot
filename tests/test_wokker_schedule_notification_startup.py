import ast
import os
import asyncio
from pathlib import Path

from aiohttp import web

from utils.wokker_notification_aiohttp_lifecycle_draft import _GATES as NEWS_GATES, _sources
from utils.wokker_notification_contract import Kind, SCHEDULE_ENQUEUE_FLAG, event_enabled
from utils.wokker_notification_schedule_startup import (
    _DATABASE, _DSN, _EMAIL, _GATES, _TASK, _target, schedule_notification_startup,
)


def test_separate_enqueue_gate_keeps_news_single_source(monkeypatch):
    for key in NEWS_GATES:
        monkeypatch.setenv(key, "1")
    monkeypatch.setenv("WOKKER_NOTIFICATION_OUTBOX_NEWS", "1")
    monkeypatch.delenv("WOKKER_NOTIFICATION_OUTBOX_SCHEDULE", raising=False)
    monkeypatch.setenv(SCHEDULE_ENQUEUE_FLAG, "1")
    assert _sources(os.environ) == ("news",)
    assert event_enabled(Kind.SCHEDULE_PUBLISHED)
    assert event_enabled(Kind.NEWS_PUBLISHED)


def test_schedule_default_off_every_gate_required_and_news_credentials_rejected():
    calls = []

    async def open_pool(*args):
        calls.append(args)

    async def unexpectedly_ran(_seconds):
        calls.append("wait")

    async def check(env):
        context = schedule_notification_startup(env=env, open_pool=open_pool, wait=unexpectedly_ran)
        app = web.Application()
        app.cleanup_ctx.append(context)
        runner = web.AppRunner(app)
        await runner.setup()
        await asyncio.sleep(0)
        assert _TASK not in app
        await runner.cleanup()

    on = {**dict.fromkeys(_GATES, "1"), _DATABASE: "fixture", _DSN: "fake", _EMAIL: "fixture@example.test"}
    for gate in _GATES:
        asyncio.run(check({**on, gate: "0"}))
    asyncio.run(check({**on, "WOKKER_WORK_NOTIFICATION_DATABASE_URL": "fake"}))
    asyncio.run(check({**on, "WOKKER_NOTIFICATION_OUTBOX_SCHEDULE": "1"}))
    asyncio.run(check({}))
    assert calls == []


def test_runtime_is_wired_in_app_as_separate_cleanup_context():
    root = ast.parse(Path("app.py").read_text())
    context_names = [ast.unparse(node.value) for node in root.body if isinstance(node, ast.Expr)
                     and ast.unparse(node.value).startswith("app.cleanup_ctx.append(")]
    assert context_names.count("app.cleanup_ctx.append(notification_startup())") == 1
    assert context_names.count("app.cleanup_ctx.append(schedule_notification_startup())") == 1


def test_pool_target_rejects_substituted_role_host_and_weakened_tls():
    import pytest
    endpoint = "aws-0-eu-west-1.pooler.supabase.com"
    base = f"postgresql://wokker_push_schedule_sender.{'x' * 20}:p%40ss@{endpoint}:5432/postgres"
    assert _target(base, "postgres")["password"] == "p@ss"
    for bad in (base.replace("schedule", "news"), base.replace(endpoint, "example.test"),
                base+"?sslmode=require", base+"#fragment", base.replace(":5432", ":6543")):
        with pytest.raises(ValueError):
            _target(bad, "postgres")
