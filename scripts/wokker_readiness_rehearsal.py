"""Disposable PG17 / two application processes. No provider credentials."""
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

DSN = "postgresql://ready:ci-only@127.0.0.1:5432/ready_test"
ROOT = Path(__file__).resolve().parents[1]
assert os.environ.get("DATABASE_URL") == DSN
assert not (ROOT / ".env").exists()
sys.path.insert(0, str(ROOT))
CID = os.environ["READINESS_TEST_CONTAINER"]
assert re.fullmatch(r"[a-f0-9]{64}", CID)
assert subprocess.check_output(["docker", "inspect", "-f", "{{.Config.Image}}", CID], text=True).strip() == "postgres:17"
assert "5432" in subprocess.check_output(["docker", "port", CID, "5432/tcp"], text=True)

def docker(*args):
    subprocess.run(["docker", *args], check=True, timeout=30)

def url(port, path):
    try:
        r = urlopen(f"http://127.0.0.1:{port}{path}", timeout=5)
    except HTTPError as exc:
        r = exc
    with r:
        return r.status, json.load(r), r.headers.get("Cache-Control")

def wait_ready(port, p):
    end = time.monotonic() + 120
    while time.monotonic() < end:
        assert p.poll() is None
        try:
            if url(port, "/readyz")[:2] == (200, {"status": "ready"}):
                return
        except (URLError, OSError, ValueError):
            pass
        time.sleep(.25)
    raise AssertionError("readiness not restored")

def launch(port):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    env.update(DATABASE_URL=DSN, ADMIN_LOGIN="adm01",
               ADMIN_PASSWORD="synthetic-readiness-test-only", PORT=str(port),
               PYTHONUNBUFFERED="1", RUN_MIGRATIONS="true")
    return subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env)

def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=10)

async def quota_boundary():
    import asyncpg
    from utils import iiko_sales_worker as iiko
    # Intentionally proves the missing network-wide reservation, not safety.
    p1 = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    p2 = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    try:
        async with p1.acquire() as c:
            await c.execute("INSERT INTO restaurants(key,name,force_status) VALUES('overlap-a','A','open'),('overlap-b','B','open')")
        results = await asyncio.gather(iiko._claim(p1, "overlap-a", None, None),
                                       iiko._claim(p2, "overlap-b", None, None))
        assert all(x is not None for x in results)
        print("BLOCKER: independent restaurant reservations can both succeed; no shared request pacing proven")
    finally:
        await p2.close()
        await p1.close()

def login_boundary():
    code = "from utils.security import _check_rate_limit; print(sum(_check_rate_limit('192.0.2.1') for _ in range(6)))"
    results = [subprocess.check_output([sys.executable, "-c", code], cwd=ROOT, text=True).strip() for _ in range(2)]
    assert results == ["5", "5"]
    print("BLOCKER: one synthetic IP gets five attempts in each independent process")

def main():
    old, new = launch(18080), launch(18081)
    try:
        for port, p in ((18080, old), (18081, new)):
            wait_ready(port, p)
            assert url(port, "/api/health")[1]["database"] == "ok"
            assert url(port, "/readyz") == (200, {"status": "ready"}, "no-store")
        docker("pause", CID)
        try:
            for port in (18080, 18081):
                start = time.monotonic()
                assert url(port, "/readyz") == (503, {"status": "not_ready"}, "no-store")
                assert time.monotonic() - start < 4
        finally:
            docker("unpause", CID)
        for port, p in ((18080, old), (18081, new)):
            wait_ready(port, p)
        docker("stop", "--time", "2", CID)
        try:
            for port in (18080, 18081):
                assert url(port, "/readyz") == (503, {"status": "not_ready"}, "no-store")
                status, body, _ = url(port, "/api/health")
                assert status == 200 and body["status"] == "degraded"
        finally:
            docker("start", CID)
        for port, p in ((18080, old), (18081, new)):
            wait_ready(port, p)
        stop(old)
        assert url(18081, "/readyz") == (200, {"status": "ready"}, "no-store")
        print("PASS: actual dual startup, PG stalled and stopped 503, legacy health 200 degraded, recovery, old stop")
    finally:
        stop(old)
        stop(new)
    asyncio.run(quota_boundary())
    login_boundary()

if __name__ == "__main__":
    main()
