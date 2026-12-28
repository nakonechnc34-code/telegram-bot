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
from scripts.wokker_scoped_quota_fixture import create_roles,role_env,install,drop_all
KEY = "a"*64
PASSWORD = "synthetic-login-limit-ci-password"
PATHS = ("/api/auth/login", "/api/admin/login", "/api/sales/login",
         "/api/control/login", "/api/control/mobile/login", "/api/timesheet/login",
         "/api/wokker/native/v1/login", "/api/portal/first-login",
         "/api/portal/first-login-challenge")


def launch(port, key=KEY, shared="1", scope=None):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    env.update(DATABASE_URL=DSN, ADMIN_LOGIN="adm01", ADMIN_PASSWORD=PASSWORD,
               PORT=str(port), PYTHONUNBUFFERED="1", RUN_MIGRATIONS="true",
               WOKKER_LOGIN_SHARED_LIMIT=shared, WOKKER_LOGIN_LIMIT_HMAC_KEY=key,
               WOKKER_EMPLOYEE_FIRST_LOGIN="1",
               WOKKER_EMPLOYEE_BROWSER_CHALLENGE="1",
               WOKKER_PORTAL_SESSION_SECRET="c"*64,
               WOKKER_NATIVE_ANDROID_ENABLED="1",
               WOKKER_NATIVE_ANDROID_PILOT_LOGINS="bad01",
               WOKKER_NATIVE_ANDROID_SESSION_SECRET="b"*64)
    env.update(role_env(DSN))
    if scope is not None:
        env.update(scope)
    return subprocess.Popen([sys.executable, "app.py"], cwd=ROOT, env=env)


def request(port, path, *, login="bad01", password="bad", ip="192.0.2.1",
            origin="https://wokkeruser.ru", invalid_body=False):
    body={"login":login,"password":password}
    if path == "/api/portal/first-login":
        body["new_password"]="synthetic-permanent-credential-2026"
    elif path == "/api/portal/first-login-challenge":
        body={"new_password":"synthetic-permanent-credential-2026"}
    if invalid_body:
        body={}
    data = json.dumps(body).encode()
    req = Request(f"http://127.0.0.1:{port}{path}", data=data,
                  headers={"Content-Type":"application/json","Host":"wokkeruser.ru",
                           "Origin":origin,"X-Forwarded-For":ip})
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
    create_roles(DSN)
    old, new = launch(18080), launch(18081)
    try:
        ready(18080,old)
        ready(18081,new)
        # No fallback even before separately-installed schema: every real route.
        for path in PATHS:
            assert request(18080,path)[0] == 503, path
        install(DSN,"login",KEY)
        # Invalid body/cross-origin requests rejected before login quota.
        for path in PATHS[-2:]:
            assert request(18080,path,origin="https://invalid.example")[0]==403
            assert request(18080,path,invalid_body=True)[0] in (400,401)
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM public.wokker_login_attempts")
            assert cur.fetchone()==(0,)
        # Both first-login endpoints consume the exact same quota as normal
        # login routes. No real account or challenge cookie is used.
        assert request(18080,PATHS[-2])[0]==401
        assert request(18081,PATHS[-1])[0]==401
        with ThreadPoolExecutor(max_workers=10) as pool:
            jobs=[pool.submit(request,18080+i%2,PATHS[i%len(PATHS)],ip=f"192.0.2.{i+1}") for i in range(12)]
            statuses=[job.result()[0] for job in jobs]
        assert statuses.count(401)==3 and statuses.count(429)==9, statuses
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
            for path in PATHS:
                assert request(18082,path)[0]==503
        finally:
            stop(mismatch)
        # Existing pooled session detects privilege drift before reservation.
        with psycopg2.connect(DSN) as conn,conn.cursor() as cur:
            cur.execute("GRANT UPDATE ON public.wokker_login_limit_config TO login_quota_runtime")
        try:
            assert request(18080,PATHS[0])[0]==503
        finally:
            with psycopg2.connect(DSN) as conn,conn.cursor() as cur:
                cur.execute("REVOKE UPDATE ON public.wokker_login_limit_config FROM login_quota_runtime")
        # Wrong or missing scoped identity must never use global DB_URL.
        for bad in ({"WOKKER_LOGIN_QUOTA_DSN":""},
                    {"WOKKER_LOGIN_QUOTA_DSN":DSN,"WOKKER_LOGIN_QUOTA_ROLE":"login"},
                    {"WOKKER_LOGIN_QUOTA_ROLE":"wrong"}):
            rejected=launch(18083,scope=bad)
            try:
                ready(18083,rejected)
                assert request(18083,PATHS[0])[0]==503
            finally:
                stop(rejected)
        assert request(18080,"/api/auth/login")[0]==401
        print("PASS: missing schema fail closed on all routes, shared 5/60s across two actual processes and forged IPs, real admin login and key mismatch")
    finally:
        stop(old)
        stop(new)
    # Legacy mode must remain usable with shared schema absent; old behavior
    # charges first-login attempts across the same process, not per endpoint.
    drop_all(DSN)
    legacy=launch(18080,shared="0")
    try:
        ready(18080,legacy)
        assert [request(18080,PATHS[-2+i%2])[0] for i in range(6)]==[401]*5+[429]
    finally:
        stop(legacy)
    install(DSN,"login",KEY)
    # Exercise exact real reserve/reset while no HTTP workers run.
    os.environ["WOKKER_LOGIN_LIMIT_HMAC_KEY"]=KEY
    from utils import login_shared_limit as limiter
    os.environ.update(role_env(DSN))
    import asyncio
    from utils.quota_scoped_pool import cleanup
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
        asyncio.run(cleanup())

if __name__=="__main__":
    main()
