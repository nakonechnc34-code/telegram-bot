"""Actual aiohttp app, two processes, isolated PostgreSQL 17 only."""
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

DSN = "postgresql://post:ci-only@127.0.0.1:5432/post_limit_test"
ROOT = Path(__file__).resolve().parents[1]
assert os.environ.get("DATABASE_URL") == DSN
assert not (ROOT / ".env").exists()
KEY = "a"*64
PASSWORD = "synthetic-post-limit-ci-password"
# Actual routes requiring auth plus unknown path. All should count as POST.
PATHS = ("/api/admin/me", "/api/auth/logout", "/api/not-a-real-endpoint")


def launch(port, *, key=KEY, limit="5", mode="1"):
    env = {k:os.environ[k] for k in ("PATH","HOME","LANG") if k in os.environ}
    env.update(DATABASE_URL=DSN, ADMIN_LOGIN="adm01", ADMIN_PASSWORD=PASSWORD,
               PORT=str(port), PYTHONUNBUFFERED="1", RUN_MIGRATIONS="true",
               API_RATE_LIMIT_PER_MINUTE=limit,
               WOKKER_POST_SHARED_LIMIT=mode, WOKKER_POST_LIMIT_HMAC_KEY=key)
    return subprocess.Popen([sys.executable,"app.py"], cwd=ROOT,env=env)


def request(port,path,*,method="POST",ip="192.0.2.1"):
    req=Request(f"http://127.0.0.1:{port}{path}",data=b"{}" if method=="POST" else None,
                method=method, headers={"Content-Type":"application/json",
                    "Host":"wokkeruser.ru","X-Forwarded-For":ip})
    try:
        r=urlopen(req,timeout=10)
    except HTTPError as exc:
        r=exc
    with r:
        return r.status, r.headers.get("Retry-After")


def ready(port,p):
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        assert p.poll() is None
        try:
            with urlopen(f"http://127.0.0.1:{port}/readyz",timeout=3) as r:
                if r.status==200:
                    return
        except (URLError,OSError,ValueError):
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
    old, new=launch(18080),launch(18081)
    try:
        ready(18080,old);ready(18081,new)
        assert request(18080,PATHS[0])[0]==503
        assert request(18081,PATHS[1])[0]==503
        assert request(18080,"/readyz",method="GET")[0]==200
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute((ROOT/"docs/sql/wokker-post-shared-limit.sql").read_text())
            cur.execute("INSERT INTO public.wokker_post_limit_config(key_fingerprint,requests_per_minute) VALUES(%s,5)",
                        (hmac.new(bytes.fromhex(KEY),b"wokker-post-key-v1",hashlib.sha256).hexdigest(),))
        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs=[pool.submit(request,18080+i%2,PATHS[i%len(PATHS)],ip=f"192.0.2.{i+1}") for i in range(12)]
            results=[j.result() for j in jobs]
        limited=[x for x in results if x[0]==429]
        served=[x for x in results if x[0]!=429]
        assert len(limited)==7 and all(x[1]=="60" for x in limited),results
        # The real handlers may legally answer 200/400/401/403/404;
        # HTTP503/500 are not an admitted request.
        assert len(served)==5 and all(x[0] in (200,400,401,403,404) for x in served),results
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*),sum(cardinality(attempted_at)) FROM public.wokker_post_attempts")
            assert cur.fetchone()==(1,5)
            cur.execute("UPDATE public.wokker_post_attempts SET attempted_at=ARRAY(SELECT unnest(attempted_at)-interval '61 sec'),updated_at=updated_at-interval '61 sec'")
        assert request(18081,PATHS[2])[0]==404
        assert request(18080,"/readyz",method="GET")[0]==200
        # Wrong key and wrong quota can't establish separate counters.
        for key,limit in (("c"*64,"5"),(KEY,"6")):
            mismatch=launch(18082,key=key,limit=limit)
            try:
                ready(18082,mismatch)
                assert request(18082,PATHS[0])[0]==503
            finally:
                stop(mismatch)
        # Simulate stale bucket only in disposable CI database.
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("UPDATE public.wokker_post_attempts SET attempted_at=ARRAY[clock_timestamp()-interval '3 minutes'],updated_at=clock_timestamp()-interval '3 minutes'")
        assert request(18081,PATHS[2])[0]==404
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT count(*),sum(cardinality(attempted_at)) FROM public.wokker_post_attempts")
            assert cur.fetchone()==(1,1)
        print("PASS: missing schema fails closed; 5/60s shared quota across real POST routes and two server processes, forged IP, expiry, unchanged GET, key/quota mismatch, bounded stale cleanup")
    finally:
        stop(old);stop(new)
    # No flag: same existing local quota, no new schema required.
    with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("DROP TABLE public.wokker_post_attempts, public.wokker_post_limit_config")
    legacy=launch(18080,mode="0")
    try:
        ready(18080,legacy)
        assert [request(18080,PATHS[2])[0] for _ in range(6)]==[404]*5+[429]
        print("PASS: OFF preserves legacy quota with no new schema")
    finally:
        stop(legacy)


if __name__=="__main__":
    main()
