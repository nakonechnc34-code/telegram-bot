"""Two WOKKER processes on a disposable PostgreSQL. No live providers."""
import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen
from uuid import uuid4

import asyncpg

DSN = "postgresql://overlap:ci-only@127.0.0.1:5432/overlap_test"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
assert os.environ.get("DATABASE_URL") == DSN, "isolated DSN required"
assert not (ROOT / ".env").exists()

def health(port):
    with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
        return r.status, json.load(r)

def ready(p, port):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        assert p.poll() is None, "application exited during startup"
        try:
            status, body = health(port)
            if status == 200 and body["database"] == "ok":
                return
        except (OSError, ValueError):
            pass
        time.sleep(.25)
    raise AssertionError("database-ready HTTP endpoint never reached")

def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=10)

def launch(port):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    env.update(DATABASE_URL=DSN, ADMIN_LOGIN="adm01",
               ADMIN_PASSWORD="synthetic-only-overlap-password",
               PORT=str(port), PYTHONUNBUFFERED="1", RUN_MIGRATIONS="true")
    return subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env)

async def claims():
    from utils import sales_telegram_schedule as sales, iiko_sales_worker as iiko
    pool1 = await asyncpg.create_pool(DSN, min_size=1, max_size=3)
    pool2 = await asyncpg.create_pool(DSN, min_size=1, max_size=3)
    try:
        # Seed only after the actual HTTP processes have stopped; they cannot send.
        async with pool1.acquire() as c:
            assert await c.fetchval("SELECT count(*) FROM users WHERE login='adm01'") == 1
            owner = await c.fetchval("SELECT user_id FROM users WHERE login='adm01'")
            assert await c.fetchval("SELECT count(*) FROM sales_telegram_dispatches") == 0
            now = datetime.now(sales.CLOCK).replace(hour=12, minute=10, second=20, microsecond=0)
            await c.execute("""INSERT INTO sales_telegram_schedules
                (territory_id,chat_id,topic_id,chat_title,topic_link,slots,enabled,revision,enabled_at,changed_by)
                VALUES($1,-123456,2,'synthetic','https://t.me/c/123456/2',ARRAY['12:10'],TRUE,$2,$3,$1)""",
                owner, uuid4(), now - timedelta(minutes=2))
            await c.execute("INSERT INTO restaurants(key,name,force_status) VALUES('overlap-lab','Synthetic','open')")
        entrants = 0
        both = asyncio.Event()
        calls = []
        async def report(*args):
            nonlocal entrants
            entrants += 1
            if entrants == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 10)
            return "synthetic message"
        def send(*args):
            calls.append(args)
            raise TimeoutError("synthetic transport uncertainty")
        with patch.object(sales, "report", report), patch.object(sales, "api", lambda: object()), patch.object(sales, "verify_group", lambda *a: None), patch.object(sales, "send", send):
            await asyncio.gather(sales.tick(pool1, now), sales.tick(pool2, now))
            assert len(calls) == 1, calls
            await sales.tick(pool2, now)
            assert len(calls) == 1
        async with pool1.acquire() as c:
            assert await c.fetchval("SELECT state FROM sales_telegram_dispatches") == "unconfirmed"
        leases = await asyncio.gather(
            iiko._claim(pool1, "overlap-lab", None, None),
            iiko._claim(pool2, "overlap-lab", None, None))
        assert sum(x is not None for x in leases) == 1, leases
        print("PASS: actual Sales scheduler concurrent claim and uncertain no-repeat; actual iiko per-restaurant claim")
    finally:
        await pool2.close()
        await pool1.close()

def main():
    old, new = launch(18080), launch(18081)
    try:
        ready(old, 18080)
        ready(new, 18081)
        for _ in range(10):
            assert health(18080)[1]["database"] == health(18081)[1]["database"] == "ok"
        stop(old)
        for _ in range(10):
            assert health(18081)[1]["database"] == "ok"
        print("PASS: concurrent cold startup, shared migrations, two HTTP endpoints, abrupt old process stop")
    finally:
        stop(old)
        stop(new)
    asyncio.run(claims())

if __name__ == "__main__":
    main()
