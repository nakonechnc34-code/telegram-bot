"""Synthetic-only capacity gate for actual registered portal Sales HTTP/PG17.
No configurable source/target, no credentials or provider calls, no deployment."""
import argparse
import asyncio
import contextvars
import hashlib
import json
import math
import os
import resource
import statistics
import subprocess
import sys
import time
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

ARMS = {
    "base": "65f2deff806eac5ce31913ce66597437baf08af8",
    "aggregate": "766b440821c095fafd444af0ae8b01ececfd2837",
    "discount": "31a86e0799bf436c6afd95dc2a346334093254c1",
}
ABCCBA = ["base", "aggregate", "discount", "discount", "aggregate", "base"]
DB = "postgresql://sales_capacity:fixture@127.0.0.1:55433/sales_capacity_fixture"
SCHEMA = "capacity_bench"
CASES = {
    "7d_all": {"period": "7d"},
    "30d_all": {"period": "30d"},
    "90d_all": {"period": "custom", "date_from": "2026-10-01", "date_to": "2026-12-29"},
    "7d_subset": {"period": "7d", "restaurant_keys": ["f01","f02","f03"]},
    "30d_hall": {"period": "30d", "channel": "hall"},
    "90d_subset": {"period": "custom", "date_from": "2026-10-01", "date_to": "2026-12-29",
                    "restaurant_keys": ["f01","f02","f03"]},
}
BAD = {
    "office": ({"period":"7d","restaurant_key":"office"}, 403, None),
    "closed": ({"period":"7d","restaurant_keys":["f01","closed"]}, 403, None),
    "foreign": ({"period":"7d","restaurant_keys":["f01","nonexistent"]}, 403, None),
    "guest": ({"period":"7d"}, 401, 200),
    "fired": ({"period":"7d"}, 401, 201),
    "no_grant": ({"period":"7d"}, 403, 202),
    "employee": ({"period":"7d"}, 403, 203),
    "origin": ({"period":"7d"}, 401, None),
    "revoked": ({"period":"7d"}, 401, 404),
}
# 72 legitimate requests per repeat, 12 per case. 144 total for mixed p99;
# per-case p99 is a nearest-rank max with n=24 and must not be used as SLO proof.
VALID_PER_REPEAT = 72
MAX_SALES_POOL = 4
ACTIVE = contextvars.ContextVar("fixture_request", default=None)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        value=datetime(2026,12,29,16,30,tzinfo=ZoneInfo("Europe/Moscow"))
        return value.astimezone(tz) if tz else value.replace(tzinfo=None)


def cookie(i):
    # Fixed public fixture only; no production identity. 43 URL-safe chars.
    return "m."+format(i,"043x")


async def guard(conn):
    actual=await conn.fetchrow("SELECT current_database(), session_user, current_setting('server_version_num')::int")
    assert tuple(actual)[:2]==("sales_capacity_fixture","sales_capacity")
    assert 170000<=actual[2]<180000


async def seed(checkout):
    import asyncpg
    from routes import portal_session
    c=await asyncpg.connect(DB)
    try:
        await guard(c)
        async with c.transaction():
            await c.execute("""
                CREATE SCHEMA capacity_bench;
                SET LOCAL search_path TO capacity_bench;
                CREATE TABLE users(user_id bigint PRIMARY KEY,full_name text,position text,
                    login text,is_super_admin boolean DEFAULT false,is_admin boolean DEFAULT false,
                    is_fired boolean DEFAULT false,permissions jsonb DEFAULT '{}');
                CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL REFERENCES users(user_id),
                    last_used_at timestamptz NOT NULL DEFAULT now());
                CREATE TABLE restaurants(key text PRIMARY KEY,name text NOT NULL,address text,sort int,
                    territory_manager_id bigint REFERENCES users(user_id),force_status text DEFAULT 'open');
            """)
            for name in ("002_create_sales_tables.sql","004_sales_order_type_settings.sql",
                         "036_sales_iiko_pilot.sql","040_sales_iiko_unknown_metrics.sql"):
                await c.execute((checkout/"database"/name).read_text())
            roles=["Руководитель проекта","HR","Территориальный управляющий","Специалист по стандартам"]
            for i in range(1,81):
                role=roles[i % len(roles)]
                await c.execute("""INSERT INTO users VALUES($1,'Synthetic',$2,$3,$4,true,false,'{"sales_access":true}')""",
                                i,role,f"fixture{i}",i%5==0)
            for i,role,fired in ((200,"Тайный гость",False),(201,"HR",True),(202,"HR",False),(203,"Сотрудник",False)):
                await c.execute("""INSERT INTO users VALUES($1,'Synthetic',$2,$3,false,true,$4,'{}')""",
                                i,role,f"fixture{i}",fired)
            secret=portal_session._portal_secret()
            for i in [*range(1,81),200,201,202,203]:
                await c.execute("INSERT INTO web_sessions(token,user_id) VALUES($1,$2)",
                                portal_session._session_db_key(cookie(i),secret),i)
            await c.execute("""
                INSERT INTO restaurants(key,name) SELECT 'f'||lpad(n::text,2,'0'),'Точка '||n
                    FROM generate_series(1,18)n;
                INSERT INTO restaurants(key,name,force_status) VALUES ('office','Офис','open'),('closed','Закрыта','closed');
                UPDATE restaurants SET territory_manager_id=2 WHERE key IN ('f01','f02','f03');
                INSERT INTO sales_order_type_settings(id,mapping) VALUES (1,
                    '{"P1":"Зал","P2":"Доставка","P3":"Приложение","P4":"Киоск"}');
                INSERT INTO sales_imports(restaurant_key,filename,file_path,status,processed_at)
                    SELECT key, d::date::text,'synthetic','completed',timestamptz '2026-12-29 12:00Z'
                    FROM restaurants CROSS JOIN generate_series(date '2026-07-02',date '2026-12-29',interval '1 day')d
                    WHERE key<>'f18';
                INSERT INTO sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint,observed_at)
                    SELECT restaurant_key,filename::date,id,repeat('a',64),timestamptz '2026-12-29 12:00Z' FROM sales_imports;
                INSERT INTO sales_records(import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                    SELECT i.id,i.restaurant_key,i.filename::date,NULL,
                        ((h+p)*10+length(i.restaurant_key)+ascii(right(i.restaurant_key,1)))::numeric,'P'||p,
                        jsonb_build_object('opening_hour',h,'iiko_hour_checks_contribution',CASE WHEN p=1 THEN 10 ELSE 0 END,
                            'iiko_hour_discount_contribution',CASE WHEN p=1 THEN 1 ELSE 0 END,
                            'iiko_verified_payment_checks',p)
                    FROM sales_imports i CROSS JOIN generate_series(9,19,2)h CROSS JOIN generate_series(1,4)p;
                -- Incomplete previous-month discounts, incomplete independent hour
                -- verification, known zero versus missing restaurants, historical return.
                UPDATE sales_records SET extra_data=extra_data-'iiko_hour_discount_contribution'
                    WHERE restaurant_key='f03' AND sale_date=date '2026-11-21' AND payment_method='P1';
                UPDATE sales_records SET extra_data=extra_data-'iiko_verified_payment_checks'
                    WHERE restaurant_key='f04' AND sale_date=date '2026-12-24' AND payment_method='P1';
                UPDATE sales_records SET total_amount=0 WHERE restaurant_key='f17';
                UPDATE sales_records SET total_amount=-200 WHERE restaurant_key='f05' AND sale_date=date '2026-09-10';
                ANALYZE restaurants; ANALYZE sales_records; ANALYZE sales_iiko_snapshots; ANALYZE sales_imports;
            """)
            assert await c.fetchval("SELECT count(*) FROM sales_records")==19*181*6*4
            print("SALES_CAPACITY_FIXTURE_ROWS",await c.fetchval("SELECT count(*) FROM sales_records"),
                  "relation_bytes",await c.fetchval("SELECT pg_total_relation_size('sales_records')"))
    finally:
        await c.close()


def normalized(body):
    # Only paired-month division may differ in last float bits due to iteration
    # order. Other monetary totals, unknown, checks and all response values exact.
    import copy
    v=copy.deepcopy(body)
    monthly=v.get("discount_month")
    if monthly is not None:
        for period in ("current","previous"):
            if monthly[period] is not None:
                monthly[period]=round(monthly[period],12)
            for r in monthly["restaurants"]:
                if r[period] is not None and r[period]["discount_share"] is not None:
                    r[period]["discount_share"]=round(r[period]["discount_share"],12)
    return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def quant(values):
    arr=sorted(values)
    return {"p50":round(statistics.median(arr),2),
            "p95":round(arr[math.ceil(.95*len(arr))-1],2),
            "p99":round(arr[math.ceil(.99*len(arr))-1],2)}


class Tracker:
    def __init__(self):
        self.by_id={}
        self.waiting=0
        self.active=0
        self.peak_wait=0
        self.peak_active=0
    def attach(self,k):
        m=Counter()
        self.by_id[k]=m
        return m


async def collect(checkout, concurrency):
    import asyncpg
    from aiohttp import web, ClientTimeout
    from aiohttp.test_utils import TestClient,TestServer
    from psycopg2.pool import ThreadedConnectionPool
    import db
    from routes import sales,portal_sales,portal_session
    from middleware.rate_limit import api_rate_middleware
    import config

    c=await asyncpg.connect(DB)
    await guard(c)
    await c.execute("SET search_path=capacity_bench")
    assert await c.fetchval("SELECT count(*) FROM sales_records")==19*181*6*4
    # Real central session lookup + TTL update SQL and current user SQL, not
    # mocked identities. Same existing auth sync pool cap. Sales pool is lab cap.
    settings={"search_path":SCHEMA,"statement_timeout":"30000","lock_timeout":"1500",
              "TimeZone":"UTC","default_transaction_read_only":"on","application_name":"sales_capacity"}
    pool=await asyncpg.create_pool(DB,min_size=2,max_size=MAX_SALES_POOL,statement_cache_size=0,
                                  server_settings=settings,init=guard)
    db._pool=ThreadedConnectionPool(2,20,DB,
        options="-c search_path=capacity_bench -c statement_timeout=30000 -c lock_timeout=1500",
        application_name="sales_capacity_auth")
    t=Tracker()

    class Trace:
        def __init__(self,conn): self.conn=conn
        def __getattr__(self,method):
            original=getattr(self.conn,method)
            if method not in {"fetch","fetchrow","fetchval"}: return original
            async def wrapped(sql,*args,**kw):
                m=ACTIVE.get()
                before=time.perf_counter()
                try:
                    data=await original(sql,*args,**kw)
                except Exception:
                    if m is not None: m["sql_failed"]+=1
                    raise
                if m is not None:
                    n=len(data) if method=="fetch" else int(data is not None)
                    m["sales_queries"]+=1
                    m["sales_rows"]+=n
                    m["sales_sql_ms"]+=(time.perf_counter()-before)*1000
                    if "AS independent_checks" in sql and "GROUP BY 1, 2, 3" in sql:
                        m["detail_rows"]+=n
                        m["detail_queries"]+=1
                return data
            return wrapped

    class TracedPool:
        @asynccontextmanager
        async def acquire(self):
            before=time.perf_counter()
            m=ACTIVE.get()
            t.waiting+=1
            t.peak_wait=max(t.peak_wait,t.waiting)
            try:
                conn=await pool.acquire()
            finally:
                t.waiting-=1
            t.active+=1
            t.peak_active=max(t.peak_active,t.active)
            if m is not None:
                m["sales_acquisitions"]+=1
                m["pool_wait_ms"]+=(time.perf_counter()-before)*1000
            try:
                yield Trace(conn)
            finally:
                t.active-=1
                await pool.release(conn)

    def trace_auth(fn):
        def read(*args):
            before=time.perf_counter()
            m=ACTIVE.get()
            value=fn(*args)
            if m is not None:
                m["auth_queries"]+=1
                m["auth_rows"]+=int(value is not None)
                m["auth_ms"]+=(time.perf_counter()-before)*1000
            return value
        return read

    @web.middleware
    async def tracking(request,handler):
        # Only in test app. Fixture label is a correlation key, never authority.
        m=t.attach(request.headers["X-Capacity-Fixture"])
        token=ACTIVE.set(m)
        try:
            return await handler(request)
        finally:
            ACTIVE.reset(token)

    # Real route and live session/directory rights; no app startup workers.
    # Default aiohttp uncaught error behavior intentionally retained (not production
    # error/rate middleware). Rate check is separately exercised below, because the
    # synthetic clients all share one loopback address.
    app=web.Application(middlewares=[tracking])
    portal_sales.register_sales(app,checkout/"frontend")
    base_headers={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN}
    endpoint="/api/portal/sales/overview"
    serial=0

    async def run(client,name,identity,kind="good"):
        nonlocal serial
        serial+=1
        rid=f"request-{serial}"
        if kind=="good":
            body=CASES[name]
            expected=200
        else:
            body,expected,override=BAD[name]
            identity=identity if override is None else override
        h={**base_headers,"Cookie":f"{portal_session.PORTAL_COOKIE_NAME}={cookie(identity)}",
           "X-Capacity-Fixture":rid}
        if name=="origin":
            h["Origin"]="https://foreign.invalid"
        before=time.perf_counter()
        async with client.post(endpoint,json={"mobile_summary":True,"channel":"all",**body},headers=h) as res:
            raw=await res.read()
            elapsed=(time.perf_counter()-before)*1000
            assert res.status==expected,(name,expected,res.status,raw[:200])
            assert "no-store" in res.headers["Cache-Control"]
            data=json.loads(raw)
        m=t.by_id.pop(rid)
        if expected==200:
            assert data["has_data"] and data["turnover"]>0
            points={r["key"] for r in data["restaurants"]}
            expected_points=set(body.get("restaurant_keys",[f"f{i:02}" for i in range(1,19)]))
            assert points==expected_points
        else:
            assert "restaurants" not in data and "turnover" not in data
            if name in {"guest","fired","no_grant","employee","origin","revoked"}:
                assert m["sales_queries"]==0  # no protected fact query on denial
            else:
                assert m["sales_queries"]==1  # directory only, no fact query
        row={k:m[k] for k in ("auth_queries","auth_rows","auth_ms","sales_queries","sales_rows","sales_sql_ms",
                              "pool_wait_ms","detail_rows","detail_queries","sales_acquisitions","sql_failed")}
        return dict(row,name=name,status=expected,elapsed_ms=elapsed,bytes=len(raw),digest=normalized(data))

    try:
        with patch.object(portal_session,"_sync_get_session_user",new=trace_auth(portal_session._sync_get_session_user)), \
             patch.object(portal_session,"_sync_get_user",new=trace_auth(portal_session._sync_get_user)), \
             patch.object(db,"get_pool",return_value=TracedPool()),patch.object(sales,"datetime",Clock):
            async with TestClient(TestServer(app),timeout=ClientTimeout(total=70)) as client:
                cold=await run(client,"7d_all",1)
                # 'cold-process', not cold PostgreSQL/page cache.
                for i,name in enumerate(CASES):
                    await run(client,name,i+1)
                # Keep deterministic case mix, equal total work, unique session per
                # client to avoid accidentally benchmarking one token's row lock.
                queue=asyncio.Queue()
                for i in range(VALID_PER_REPEAT):
                    queue.put_nowait((list(CASES)[i%len(CASES)],i+1,"good"))
                    if i%8==0:
                        queue.put_nowait((list(BAD)[i//8],80,"bad"))
                rows=[]
                t.peak_wait=t.peak_active=0
                start=time.perf_counter()
                cpu0=time.process_time()
                async def worker():
                    while not queue.empty():
                        name,i,kind=queue.get_nowait()
                        rows.append(await run(client,name,i,kind))
                await asyncio.gather(*(worker() for _ in range(concurrency)))
                wall=time.perf_counter()-start
                cpu=time.process_time()-cpu0
                load={"seconds":wall,"process_cpu_seconds":cpu,"samples":rows,
                      "peak_sales_connections":t.peak_active,"peak_acquire_calls":t.peak_wait,
                      "process_peak_rss_mib":resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                      "pool_size":pool.get_size(),"max_sales_pool":MAX_SALES_POOL}
                assert len(rows)==VALID_PER_REPEAT+len(BAD)
                assert t.peak_active<=MAX_SALES_POOL and t.active==t.waiting==0
                assert pool.get_idle_size()==pool.get_size()

                # Separate failure drills after latency sample. Saturated pool:
                # current route supplies no acquire deadline. After deliberately
                # holding every connection, release and ensure work recovers.
                holders=[await pool.acquire() for _ in range(MAX_SALES_POOL)]
                blocked=asyncio.create_task(run(client,"7d_subset",75))
                try:
                    for _ in range(70):
                        if t.waiting: break
                        await asyncio.sleep(.01)
                    assert t.waiting and not blocked.done()
                    await asyncio.sleep(.15)
                    assert not blocked.done()
                finally:
                    for conn in holders: await pool.release(conn)
                unblocked=await blocked
                assert unblocked["pool_wait_ms"]>=125
                # Table lock fixture: actual SQL lock_timeout now forces request
                # failure, not a stale or fabricated successful Sales response.
                async with c.transaction():
                    await c.execute("LOCK TABLE sales_records IN ACCESS EXCLUSIVE MODE")
                    headers={**base_headers,"Cookie":f"{portal_session.PORTAL_COOKIE_NAME}={cookie(76)}",
                             "X-Capacity-Fixture":"lock-drill"}
                    before=time.perf_counter()
                    async with client.post(endpoint,json={"mobile_summary":True,"period":"7d"},
                                           headers=headers) as res:
                        failure_body=await res.read()
                        lock_status=res.status
                    lock_ms=(time.perf_counter()-before)*1000
                    assert lock_status==500 and b'"turnover"' not in failure_body
                    assert t.by_id.pop("lock-drill")["sql_failed"]==1
                recovered=await run(client,"7d_subset",75)
                assert recovered["digest"]==unblocked["digest"]
                # Prove session revoke invalidates next request, not just missing token.
                a=77
                await run(client,"7d_subset",a)
                key=portal_session._session_db_key(cookie(a),portal_session._portal_secret())
                await c.execute("DELETE FROM web_sessions WHERE token=$1",key)
                try:
                    h={**base_headers,"Cookie":f"{portal_session.PORTAL_COOKIE_NAME}={cookie(a)}",
                        "X-Capacity-Fixture":"revoke-drill"}
                    async with client.post(endpoint,json={"mobile_summary":True,"period":"7d"},headers=h) as res:
                        assert res.status==401 and "no-store" in res.headers["Cache-Control"]
                    assert t.by_id.pop("revoke-drill")["sales_queries"]==0
                finally:
                    await c.execute("INSERT INTO web_sessions(token,user_id) VALUES($1,$2)",key,a)
                assert t.active==t.waiting==0 and pool.get_idle_size()==pool.get_size()
                load["failure"]={"saturation_wait_ms":unblocked["pool_wait_ms"],"lock_status":lock_status,
                                 "lock_ms":lock_ms,"recovery":True,"revoke_no_sales":True}
            # Real existing rate limiter independently, with 5 requests over a
            # 3-request test limit (no DB work, no production config changes).
            app2=web.Application(middlewares=[api_rate_middleware])
            async def ping(request): return web.Response(text="fixture")
            app2.router.add_post("/fixture",ping)
            with patch.object(config,"API_RATE_LIMIT_PER_MINUTE",3):
                async with TestClient(TestServer(app2)) as rclient:
                    statuses=[]
                    for _ in range(5):
                        async with rclient.post("/fixture") as res:
                            statuses.append(res.status)
                            if res.status==429: assert res.headers["Retry-After"]=="60"
                    assert statuses==[200,200,200,429,429],statuses
            load["rate_limiter_fixture"]=statuses
            load["cold_process"]=cold
            return load
    finally:
        await asyncio.wait_for(pool.close(),timeout=10)
        db.close_pool()
        await c.close()


def compare(inputs,concurrency):
    reports=[json.loads(p.read_text()) for p in inputs]
    assert [r["arm"] for r in reports]==ABCCBA
    assert all(r["sha"]==ARMS[r["arm"]] and r["concurrency"]==concurrency for r in reports)
    for name in [*CASES,*BAD]:
        samples=[s for r in reports for s in r["load"]["samples"] if s["name"]==name]
        assert len({s["digest"] for s in samples})==1,("Response semantics mismatch",name)
    out={}
    for arm in ARMS:
        load=[r["load"] for r in reports if r["arm"]==arm]
        valid=[x for r in load for x in r["samples"] if x["status"]==200]
        denied=[x for r in load for x in r["samples"] if x["status"]!=200]
        assert len(valid)==2*VALID_PER_REPEAT and len(denied)==2*len(BAD)
        fields=("elapsed_ms","sales_queries","sales_rows","auth_queries","detail_rows","sales_sql_ms","pool_wait_ms","bytes")
        out[arm]={"mix":{k:quant([s[k] for s in valid]) for k in fields},
                  "by_case":{name:{k:quant([s[k] for s in valid if s["name"]==name])
                                   for k in fields} for name in CASES},
                  "denied_latency_ms":quant([s["elapsed_ms"] for s in denied]),
                  "cpu_seconds":round(sum(r["process_cpu_seconds"] for r in load),2),
                  "elapsed_seconds":round(sum(r["seconds"] for r in load),2),
                  "throughput_ok_rps":round(len(valid)/sum(r["seconds"] for r in load),2),
                  "process_peak_rss_mib":round(max(r["process_peak_rss_mib"] for r in load),2),
                  "peak_sales_connections":max(r["peak_sales_connections"] for r in load),
                  "peak_acquire_calls":max(r["peak_acquire_calls"] for r in load),
                  "cold_process_ms":[round(r["cold_process"]["elapsed_ms"],2) for r in load],
                  "fault":[r["failure"] for r in load]}
        assert all(r["rate_limiter_fixture"]==[200,200,200,429,429] for r in load)
        assert all(r["failure"]["recovery"] and r["failure"]["revoke_no_sales"] for r in load)
    for arm in ("aggregate","discount"):
        out[arm]["p95_reduction_pct"]=round(100*(1-out[arm]["mix"]["elapsed_ms"]["p95"]/
                                                    out["base"]["mix"]["elapsed_ms"]["p95"]),1)
        out[arm]["p50_reduction_pct"]=round(100*(1-out[arm]["mix"]["elapsed_ms"]["p50"]/
                                                    out["base"]["mix"]["elapsed_ms"]["p50"]),1)
    return {"concurrency":concurrency,"sha":ARMS,"good_samples_per_arm":2*VALID_PER_REPEAT,
            "source_rows":19*181*6*4,"arms":out}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["seed","collect","compare"])
    p.add_argument("--concurrency",type=int,choices=[1,5,10,20],default=1)
    p.add_argument("paths",type=Path,nargs="+")
    a=p.parse_intermixed_args()
    if a.command=="compare":
        print("SALES_CAPACITY_EVIDENCE="+json.dumps(compare(a.paths,a.concurrency),sort_keys=True));return
    checkout=a.paths[0].resolve()
    sha=subprocess.check_output(["git","-C",str(checkout),"rev-parse","HEAD"],text=True).strip()
    arm=next(k for k,v in ARMS.items() if v==sha)
    assert os.environ.get("SALES_CAPACITY_FIXTURE")=="1" and os.environ.get("DATABASE_URL")==DB
    assert not (checkout/".env").exists()
    assert os.environ.get("WOKKER_PORTAL_SESSION_SECRET")=="ab"*32
    # Legacy unrelated provider paths are not called. Enable only tested flags.
    os.environ["WOKKER_SALES_PORTAL_AGGREGATE_KERNEL"]="1" if arm=="aggregate" else "0"
    os.environ["WOKKER_SALES_PORTAL_DISCOUNT_MONTH_KERNEL"]="1" if arm=="discount" else "0"
    os.environ["WOKKER_PORTAL_PILOT"]="1"
    os.environ["WOKKER_PORTAL_PRIMARY"]="1"
    # Synthetic process memory budget (virtual address space, not hard resident).
    # In workflow the database has 2 GiB cgroup memory, leaving headroom within 8 GiB.
    resource.setrlimit(resource.RLIMIT_AS,(3*1024**3,3*1024**3))
    assert len(os.sched_getaffinity(0))==2
    sys.path.insert(0,str(checkout))
    if a.command=="seed":
        assert arm=="base"
        asyncio.run(seed(checkout))
    else:
        load=asyncio.run(collect(checkout,a.concurrency))
        a.paths[1].write_text(json.dumps({"sha":sha,"arm":arm,"concurrency":a.concurrency,"load":load}))


if __name__=="__main__":
    main()
