"""Disposable process-restart proof; neither live Iiko nor Telegram is usable."""
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import timedelta

import pytest

from tests.test_iiko_stoplists_adapter import PLAN as SOURCE, Method
from tests.test_stoplists_multi_route_fixture import (
    lab, store, route_set, read, publish, enable,
)
from tests.test_stoplists_outbox_fixture import STAMP, RECEIPT, rows
from utils.stoplists_outbox_fixture import FLAG, FixtureStore, MockOutcome, ScriptedMockSender
from utils.stoplists_multi_route_fixture import MultiRouteScheduler
from utils.stoplists_runtime_fixture import DISPATCH_FLAG


def child(action):
    # This executable is a test-only harness, not a production worker.
    source = replace(SOURCE, valid_until=STAMP + timedelta(days=2))
    routes, points = route_set(source, STAMP + timedelta(days=1))
    db = FixtureStore(os.environ["STOPLIST_OUTBOX_TEST_DSN"])
    scheduler = MultiRouteScheduler(db)
    sender = ScriptedMockSender([MockOutcome("accepted", RECEIPT)])
    now = STAMP + timedelta(minutes=3)
    if action == "crash":
        # Actual dispatch reaches committed claim and mock receipt; process
        # terminates before receipt commit, just like unknown provider outcome.
        db.complete = lambda *a, **k: os._exit(23)
    elif action == "recheck":
        now += timedelta(seconds=65)
    elif action != "accept":
        return 64
    status = scheduler.dispatch_tick(routes, points, source, routes[0].route_id, sender, now)
    print(json.dumps({"state": status, "calls": len(sender.calls)}))
    return 0


def run_module(module, env, *args):
    return subprocess.run([sys.executable, "-m", module, *args],
                          env=env, text=True, capture_output=True, timeout=30)


def test_real_entrypoints_off_and_explicit_stoplist_hold():
    # Poison any accidental live configuration by omitting it completely.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "PYTHONPATH")
           if k in os.environ}
    for mode, code, state in [("off", 0, "off"), ("external", 78, "hold"),
                              ("invalid", 78, "hold")]:
        result = run_module("scripts.stoplists_worker", {**env, "WOKKER_STOPLIST_WORKER_MODE": mode})
        assert result.returncode == code
        assert json.loads(result.stdout)["state"] == state
        assert json.loads(result.stdout)["ready"] is False
    result = run_module("scripts.vendor_worker", {
        **env, "WOKKER_VENDOR_WORKER_MODE": "off",
        "WOKKER_VENDOR_PERIODIC_AUTO_PREPARE": "0",
    })
    assert result.returncode == 0


@pytest.mark.skipif(not os.getenv("STOPLIST_OUTBOX_TEST_DSN") or os.getenv(FLAG) != "1",
                    reason="explicit disposable stop-list PostgreSQL only")
def test_process_restart_keeps_receipt_and_never_replays_unknown(lab, monkeypatch):
    enable(monkeypatch)
    monkeypatch.setenv(DISPATCH_FLAG, "1")
    multi, source, routes, points, broker = lab
    baseline, proofs = read(broker, source)
    assert publish(lab, baseline, proofs) == ()
    for i in (0, 9):
        broker.responses[Method.STOP_LISTS]["terminalGroupStopLists"][i]["items"][0]["items"] = []
    changed, proofs = read(broker, source)
    assert len(publish(lab, changed, proofs)) == 4
    assert len(broker.calls) == 8  # one bounded batch per observation, not per route
    env = {**os.environ}
    module = "tests.test_notification_worker_restart_pg"

    accepted = run_module(module, env, "accept")
    assert accepted.returncode == 0, accepted.stderr
    assert json.loads(accepted.stdout) == {"state": "sent", "calls": 1}
    crashed = run_module(module, env, "crash")
    assert crashed.returncode == 23
    with multi.store.transaction() as cur:
        cur.execute("SELECT state,attempts,receipt FROM public.stoplists_outbox_draft WHERE topic=%s ORDER BY state",
                    (routes[0].plan["topic"],))
        assert cur.fetchall() == [("claimed", 1, None), ("sent", 1, RECEIPT)]

    # Restart the independent Vendor executable in OFF mode; it has no relation
    # to this stop-list ledger. Then restart the stop-list dispatch process.
    result = run_module("scripts.vendor_worker", {**env, "WOKKER_VENDOR_WORKER_MODE": "off"})
    assert result.returncode == 0
    restarted = run_module(module, env, "recheck")
    assert restarted.returncode == 0, restarted.stderr
    assert json.loads(restarted.stdout) == {"state": "empty", "calls": 0}
    assert publish(lab, changed, proofs) == ()
    with multi.store.transaction() as cur:
        cur.execute("SELECT state,attempts,receipt FROM public.stoplists_outbox_draft WHERE topic=%s ORDER BY state",
                    (routes[0].plan["topic"],))
        assert cur.fetchall() == [("sent", 1, RECEIPT), ("uncertain", 1, None)]
        cur.execute("SELECT state,attempts,receipt FROM public.stoplists_outbox_draft WHERE topic=%s",
                    (routes[1].plan["topic"],))
        assert cur.fetchall() == [("ready", 0, None)] * 2
    assert len(rows(multi.store)) == 4


if __name__ == "__main__":
    raise SystemExit(child(sys.argv[1]) if len(sys.argv) == 2 else 64)
