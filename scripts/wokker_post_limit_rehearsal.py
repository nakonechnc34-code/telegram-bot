"""Actual aiohttp app, two processes, isolated PostgreSQL 17 only."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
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
import asyncpg

DSN = "postgresql://post:ci-only@127.0.0.1:5432/post_limit_test"
ROOT = Path(__file__).resolve().parents[1]
assert os.environ.get("DATABASE_URL") == DSN
assert not (ROOT / ".env").exists()
sys.path.insert(0,str(ROOT))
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


def role_contract():
    from utils import post_shared_limit as limiter
    import db
    async def verify():
        os.environ["WOKKER_POST_SHARED_LIMIT"]="1"
        os.environ["WOKKER_POST_LIMIT_HMAC_KEY"]=KEY
        async with asyncpg.create_pool(
            "postgresql://post_quota_runtime:ci-runtime-only@127.0.0.1:5432/post_limit_test",
            min_size=1,max_size=2,statement_cache_size=0
        ) as pool:
            db._async_pool=pool
            try:
                result=await limiter.admit("192.0.2.147",5)
                assert result==(True,False),result
                async with pool.acquire() as con:
                    row=await con.fetchrow("SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user")
                    assert tuple(row)==(False,False)
                    try:
                        await con.execute("UPDATE public.wokker_post_limit_config SET requests_per_minute=6")
                        raise AssertionError("runtime config mutation accepted")
                    except asyncpg.InsufficientPrivilegeError:
                        pass
                    try:
                        await con.execute("TRUNCATE public.wokker_post_attempts")
                        raise AssertionError("runtime TRUNCATE accepted")
                    except asyncpg.InsufficientPrivilegeError:
                        pass
            finally:
                db._async_pool=None
    asyncio.run(verify())
    print("PASS: non-superuser/no-BYPASSRLS role can reserve; config mutation and TRUNCATE denied")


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
        # A locked bucket cannot silently fall back to process-local admission.
        with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
            cur.execute("SELECT bucket FROM public.wokker_post_attempts FOR UPDATE")
            started=time.monotonic()
            assert request(18081,PATHS[2])[0]==503
            assert time.monotonic()-started < 4
            cur.execute("SELECT sum(cardinality(attempted_at)) FROM public.wokker_post_attempts")
            assert cur.fetchone()==(1,)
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
    # Separate actual non-superuser role: exact grant/policies under FORCE-RLS.
    # This proves the SQL contract without proposing a production role.
    with psycopg2.connect(DSN) as conn, conn.cursor() as cur:
        cur.execute("""CREATE ROLE post_quota_runtime LOGIN PASSWORD 'ci-runtime-only'
            NOSUPERUSER NOINHERIT NOBYPASSRLS NOREPLICATION""")
        cur.execute("GRANT USAGE ON SCHEMA public TO post_quota_runtime")
        cur.execute("GRANT SELECT ON public.wokker_post_limit_config TO post_quota_runtime")
        cur.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.wokker_post_attempts TO post_quota_runtime")
        cur.execute("CREATE POLICY quota_config_read ON public.wokker_post_limit_config FOR SELECT TO post_quota_runtime USING (true)")
        cur.execute("CREATE POLICY quota_attempts_runtime ON public.wokker_post_attempts FOR ALL TO post_quota_runtime USING (true) WITH CHECK (true)")
    role_contract()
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
