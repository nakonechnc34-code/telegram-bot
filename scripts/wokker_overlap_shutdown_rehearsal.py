"""Exact old/new real HTTP and cross-process durable claim rehearsal.
Disposable PG17, synthetic credentials, no live provider calls.
"""
import asyncio
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from urllib.request import Request, urlopen
from uuid import uuid4

import asyncpg

DSN = "postgresql://overlap:ci-only@127.0.0.1:5432/overlap_test"
PASSWORD = "synthetic-only-overlap-password"
ROOT = Path(__file__).resolve().parents[1]
OLD = Path(os.environ["OVERLAP_OLD_TREE"]).resolve()
assert os.environ.get("DATABASE_URL") == DSN, "isolated DSN required"
assert os.environ.get("ADMIN_PASSWORD") == PASSWORD, "synthetic password required"
assert OLD != ROOT and not (ROOT / ".env").exists() and not (OLD / ".env").exists()


def environment(port=18080, vendor_missing_flag="0"):
    assert vendor_missing_flag in ("0", "1")
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    env.update(DATABASE_URL=DSN, ADMIN_LOGIN="adm01", ADMIN_PASSWORD=PASSWORD,
               PORT=str(port), PYTHONUNBUFFERED="1", RUN_MIGRATIONS="true",
               OVERLAP_OLD_TREE=str(OLD),
               # Exercise the #787 flag in both states, without configuring
               # an authenticated source or any actual provider worker.
               WOKKER_VENDOR_PERIODIC_DEFERRED_MISSING=vendor_missing_flag,
               WOKKER_VENDOR_PERIODIC_AUTO_PREPARE="0",
               WOKKER_VENDOR_PERIODIC_ORDER_ALERTS="0",
               WOKKER_VENDOR_PERIODIC_TRANSPORT_ALLOWED="0",
               WOKKER_VENDOR_PERIODIC_HEALTH_MONITOR="0",
               WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH="0",
               WOKKER_VENDOR_OBSERVATION_SEND="0")
    return env


def request(port, path, body=None, token=None):
    headers = {"Host": "wokkeruser.ru", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(f"http://127.0.0.1:{port}{path}", data=data,
                         headers=headers), timeout=5) as r:
        return r.status, json.load(r)


def launch(tree, port, log, vendor_missing_flag):
    return subprocess.Popen([sys.executable, "app.py"], cwd=tree,
                            env=environment(port, vendor_missing_flag), stdout=log, stderr=subprocess.STDOUT)


def ready(p, port):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        assert p.poll() is None, "replica exited while starting"
        try:
            if request(port, "/readyz") == (200, {"status": "ready"}):
                return
        except (OSError, ValueError):
            pass
        time.sleep(.25)
    raise AssertionError("replica not ready")


def terminate(p, expected):
    p.terminate()
    # Never turn a forced kill into a graceful-shutdown pass.
    assert p.wait(timeout=25) == expected, "unexpected exit status"


def check_session(port, token):
    status, profile = request(port, "/api/admin/me", {}, token)
    assert status == 200 and profile["is_admin"]
    assert profile["profile"]["login"] == "adm01"


def http_rehearsal(scratch, vendor_missing_flag):
    logs = [(scratch / name).open("w+b") for name in ("old.log", "new.log", "peer.log", "rollback.log")]
    processes = []
    try:
        # Seed old schema through the actual baseline app, then start the candidate
        # while it is serving. No hand-coded DDL or production dump.
        old = launch(OLD, 18080, logs[0], vendor_missing_flag); processes.append(old)
        ready(old, 18080)
        status, login = request(18080, "/api/admin/login",
                                {"login": "adm01", "password": PASSWORD})
        assert status == 200 and login["ok"]
        token = login["token"]
        check_session(18080, token)
        new = launch(ROOT, 18081, logs[1], vendor_missing_flag); processes.append(new)
        ready(new, 18081)
        for _ in range(3):
            check_session(18080, token)
            check_session(18081, token)
        # Exact old baseline terminated as a signal, proving prior shutdown defect.
        terminate(old, -signal.SIGTERM)
        check_session(18081, token)
        peer = launch(ROOT, 18080, logs[2], vendor_missing_flag); processes.append(peer)
        ready(peer, 18080)
        check_session(18080, token)
        terminate(new, 0)
        logs[1].seek(0)
        assert "Завершение работы сервера".encode() in logs[1].read()
        for _ in range(3):
            check_session(18080, token)
            assert request(18080, "/readyz") == (200, {"status": "ready"})
        terminate(peer, 0)
        print("PASS old/new schema startup, shared admin session, old SIGTERM baseline, candidate clean SIGTERM exit, surviving replica", flush=True)
        # Rehearse a singleton rollback to the exact current PR base, after
        # both candidate replicas have fully stopped. No schema reset/restore.
        rollback = launch(OLD, 18080, logs[3], vendor_missing_flag); processes.append(rollback)
        ready(rollback, 18080)
        for _ in range(3):
            check_session(18080, token)
            assert request(18080, "/readyz") == (200, {"status": "ready"})
        # The old image also issues a fresh real login on the same database.
        status, login = request(18080, "/api/admin/login",
                                {"login": "adm01", "password": PASSWORD})
        assert status == 200 and login["ok"]
        check_session(18080, login["token"])
        terminate(rollback, -signal.SIGTERM)
        for log in logs:
            log.seek(0)
            output = log.read()
            assert b"Vendor automatic intake:" not in output
            assert b"Vendor periodic:" not in output
        print("PASS exact base->candidate->base singleton rollback, shared session and fresh admin login on unchanged DB; Vendor deferred-missing flag="
              + vendor_missing_flag + ", source workers OFF", flush=True)
    finally:
        for p in processes:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=10)
        # Synthetic logs only, and only on failure. Never print bearer token.
        if sys.exc_info()[0]:
            print("HTTP rehearsal failed; inspect process exit status")
        for log in logs:
            log.close()


async def claim_child(kind, tree, scratch, name, stamp):
    # The script belongs to the candidate but imports runtime from the selected exact tree.
    sys.path.insert(0, str(tree))
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    try:
        if kind == "iiko":
            from utils import iiko_sales_worker as iiko
            result = await iiko._claim(pool, "overlap-lab", None, None)
            return 0 if result is not None else 23
        from unittest.mock import patch
        from utils import sales_telegram_schedule as sales
        async def report(*args):
            if name in ("old", "new"):
                (scratch / f"{name}.ready").touch()
                end = time.monotonic() + 15
                while not (scratch / "old.ready").exists() or not (scratch / "new.ready").exists():
                    assert time.monotonic() < end, "concurrent preflight barrier"
                    await asyncio.sleep(.05)
            return "synthetic message"
        def send(client, chat, topic, message):
            assert (chat, topic, message) == (-123456, 2, "synthetic message")
            # A local fake recipient durably accepts the message; process dies
            # before the scheduler can mark it sent. This is not a real provider.
            fd = os.open(scratch / "fake-accept.log", os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
            try:
                os.write(fd, (name + "\n").encode())
                os.fsync(fd)
            finally:
                os.close(fd)
            os._exit(91)
        with patch.object(sales, "report", report), patch.object(sales, "api", lambda: object()), \
             patch.object(sales, "verify_group", lambda *a: None), patch.object(sales, "send", send):
            await sales.tick(pool, stamp)
        return 0
    finally:
        await pool.close()


def child(kind, tree, scratch, name, stamp):
    return subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child",
                             kind, str(tree), str(scratch), name, stamp.isoformat()],
                            cwd=tree, env=environment())


def finish_children(procs, expected):
    try:
        assert sorted(p.wait(timeout=30) for p in procs) == sorted(expected)
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=10)


async def claim_rehearsal(scratch):
    sys.path.insert(0, str(ROOT))
    from utils import sales_telegram_schedule as sales
    now = datetime.now(sales.CLOCK).replace(hour=12, minute=10, second=20, microsecond=0)
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    try:
        async with pool.acquire() as c:
            assert await c.fetchval("SELECT count(*) FROM users WHERE login='adm01'") == 1
            owner = await c.fetchval("SELECT user_id FROM users WHERE login='adm01'")
            assert await c.fetchval("SELECT count(*) FROM sales_telegram_dispatches") == 0
            await c.execute("""INSERT INTO sales_telegram_schedules
                (territory_id,chat_id,topic_id,chat_title,topic_link,slots,enabled,revision,enabled_at,changed_by)
                VALUES($1,-123456,2,'synthetic','https://t.me/c/123456/2',ARRAY['12:10','14:10'],TRUE,$2,$3,$1)""",
                owner, uuid4(), now - timedelta(minutes=2))
            await c.execute("INSERT INTO restaurants(key,name,force_status) VALUES('overlap-lab','Synthetic','open')")
        # No running application background loops during synthetic sends.
        finish_children([child("sales", OLD, scratch, "old", now),
                         child("sales", ROOT, scratch, "new", now)], [0, 91])
        assert len((scratch / "fake-accept.log").read_text().splitlines()) == 1
        async with pool.acquire() as c:
            assert await c.fetchval("SELECT count(*) FROM sales_telegram_dispatches WHERE state='attempted'") == 1
        finish_children([child("sales", ROOT, scratch, "restart", now)], [0])
        assert len((scratch / "fake-accept.log").read_text().splitlines()) == 1
        async with pool.acquire() as c:
            assert await c.fetchval("SELECT count(*) FROM sales_telegram_dispatches") == 1
        # A distinct slot ensures this durable attempted claim originates
        # from candidate code, not the nondeterministic old/new race above.
        rollback_slot = now.replace(hour=14)
        finish_children([child("sales", ROOT, scratch, "candidate-rollback", rollback_slot)], [91])
        assert (scratch / "fake-accept.log").read_text().splitlines()[-1] == "candidate-rollback"
        assert len((scratch / "fake-accept.log").read_text().splitlines()) == 2
        async with pool.acquire() as c:
            assert await c.fetchval("SELECT count(*) FROM sales_telegram_dispatches WHERE state='attempted'") == 2
        finish_children([child("sales", OLD, scratch, "base-rollback", rollback_slot)], [0])
        assert len((scratch / "fake-accept.log").read_text().splitlines()) == 2
        async with pool.acquire() as c:
            assert await c.fetchval("SELECT count(*) FROM sales_telegram_dispatches") == 2
        print("PASS exact base rollback did not replay candidate-originated durable attempted claim", flush=True)
        finish_children([child("iiko", OLD, scratch, "old-iiko", now),
                         child("iiko", ROOT, scratch, "new-iiko", now)], [0, 23])
        print("PASS separate old/new processes: one fake Sales accept, crash before final state, no replay after restart, one iiko per-restaurant claim", flush=True)
    finally:
        await pool.close()


if __name__ == "__main__":
    if len(sys.argv) > 1:
        assert len(sys.argv) == 7 and sys.argv[1] == "--child"
        kind, tree, scratch, name, stamp = sys.argv[2:]
        tree = Path(tree).resolve()
        assert tree in (OLD, ROOT) and kind in ("sales", "iiko")
        sys.exit(asyncio.run(claim_child(kind, tree, Path(scratch), name, datetime.fromisoformat(stamp))))
    with tempfile.TemporaryDirectory(prefix="wokker-overlap-") as directory:
        scratch = Path(directory)
        for vendor_missing_flag in ("0", "1"):
            http_rehearsal(scratch, vendor_missing_flag)
        asyncio.run(claim_rehearsal(scratch))
