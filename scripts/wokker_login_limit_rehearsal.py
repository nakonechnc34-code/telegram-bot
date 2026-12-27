"""Actual login endpoints across two isolated WOKKER processes."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg2

DSN = "postgresql://login:ci-only@127.0.0.1:5432/login_limit_test"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
assert os.environ.get("DATABASE_URL") == DSN
assert not (ROOT / ".env").exists()
KEY = "a"*64
PASSWORD = "synthetic-login-limit-ci-password"
PATHS = ("/api/auth/login", "/api/admin/login", "/api/sales/login",
         "/api/control/login", "/api/control/mobile/login", "/api/timesheet/login",
         "/api/wokker/native/v1/login")


def launch(port, key=KEY):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    env.update(DATABASE_URL=DSN, ADMIN_LOGIN="adm01", ADMIN_PASSWORD=PASSWORD,
               PORT=str(port), PYTHONUNBUFFERED="1", RUN_MIGRATIONS="true",
               WOKKER_LOGIN_SHARED_LIMIT="1", WOKKER_LOGIN_LIMIT_HMAC_KEY=key,
               WOKKER_NATIVE_ANDROID_ENABLED="1",
               WOKKER_NATIVE_ANDROID_PILOT_LOGINS="bad01",
               WOKKER_NATIVE_ANDROID_SESSION_SECRET="b"*64)
    return subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env)


def request(port, path, *, login="bad01", password="bad", ip="192.0.2.1"):
    data = json.dumps({"login":login,"password":password}).encode()
    req = Request(f"http://127.0.0.1:{port}{path}", data=data,
                  headers={"Content-Type":"application/json","Host":"wokkeruser.ru",
                           "X-Forwarded-For":ip})
    try:
        r = urlopen(req, timeout=10)
    except HTTPError as exc:
        r = exc
    with r:
        return r.status, json.load(r)


def ready(port, p):
    end = time.monotonic()+120
    while time.monotonic()<end:
        assert p.poll() is None
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/health",timeout=3) as r:
                if json.load(r)["database"]=="ok":
                    return
        except (URLError, OSError, ValueError):
            pass
        time.sleep(.25)
    raise AssertionError("startup timeout")


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(timeout=10)


def main():
    old, new = launch(18080), launch(18081)
    try:
        ready(18080,old)
        ready(18081,new)
        # No fallback even before separately-installed schema: every real route.
        for path in PATHS:
            assert request(18080,path)[0] == 503, path
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute((ROOT/"docs/sql/wokker-login-shared-limit.sql").read_text())
            cur.execute("INSERT INTO public.wokker_login_limit_config(key_fingerprint) VALUES(%s)",
                        (hmac.new(bytes.fromhex(KEY),b"wokker-login-key-v1",hashlib.sha256).hexdigest(),))
        # Two server processes, same real peer, changing forged forwarded IPs.
        with ThreadPoolExecutor(max_workers=10) as pool:
            jobs=[pool.submit(request,18080+i%2,PATHS[i%len(PATHS)],ip=f"192.0.2.{i+1}") for i in range(14)]
            statuses=[job.result()[0] for job in jobs]
        assert statuses.count(401)==5 and statuses.count(429)==9, statuses
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*),sum(cardinality(attempt_ids)) FROM public.wokker_login_attempts")
            assert cur.fetchone()==(1,5)
            # Advance only synthetic quota timestamps; no waiting a minute.
            cur.execute("""UPDATE public.wokker_login_attempts SET
                attempted_at=ARRAY(SELECT unnest(attempted_at)-interval '61 sec'),
                updated_at=updated_at-interval '61 sec'""")
        status, body=request(18081,"/api/admin/login",login="adm01",password=PASSWORD)
        assert status==200 and body["ok"] and body["is_admin"]
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT cardinality(attempt_ids) FROM public.wokker_login_attempts")
            assert cur.fetchone()==(0,)
        mismatch=launch(18082,key="c"*64)
        try:
            ready(18082,mismatch)
            assert request(18082,"/api/auth/login")[0]==503
        finally:
            stop(mismatch)
        assert request(18080,"/api/auth/login")[0]==401
        print("PASS: missing schema fail closed on all routes, shared 5/60s across two actual processes and forged IPs, real admin login and key mismatch")
    finally:
        stop(old)
        stop(new)
    # Exercise exact real reserve/reset while no HTTP workers run.
    os.environ["WOKKER_LOGIN_LIMIT_HMAC_KEY"]=KEY
    from utils import login_shared_limit as limiter
    from db import close_pool
    try:
        a=limiter.reserve("192.0.2.101")
        b=limiter.reserve("192.0.2.101")
        assert a and b and a[0]==b[0]
        limiter.reset(a)
        limiter.reset(a) # stale repeat cannot erase b
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT attempt_ids::text[] FROM public.wokker_login_attempts WHERE bucket=%s",(b[0],))
            assert cur.fetchone()[0]==[b[1]]
            cur.execute("UPDATE public.wokker_login_attempts SET updated_at=clock_timestamp()-interval '3 minutes',attempted_at=ARRAY[clock_timestamp()-interval '3 minutes'] WHERE bucket=%s",(b[0],))
        limiter.reserve("192.0.2.102")
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1 FROM public.wokker_login_attempts WHERE bucket=%s",(b[0],))
            assert cur.fetchone() is None
        print("PASS: successful reset preserves later reservation; stale reset no effect; bounded expired-row cleanup")
    finally:
        close_pool()

if __name__=="__main__":
    main()
