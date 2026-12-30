"""Fixture-only HTTP/PG17 benchmark. Caller supplies a *checkout path*, never a DB URL/host."""
import argparse
import asyncio
import hashlib
import json
import math
import os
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

BASE = "65f2deff806eac5ce31913ce66597437baf08af8"
CANDIDATE = "f88b62a4bce037728a991e045fc52118fc51108f"
DB = "postgresql://sales_bench:fixture@127.0.0.1:55432/sales_bench_fixture"
MODE = "WOKKER_SALES_PORTAL_AGGREGATE_KERNEL"
CASES = {
    "today_network":{"period":"1d"},
    "7d_network":{"period":"7d"},
    "30d_network":{"period":"30d"},
    "7d_selected":{"period":"7d", "restaurant_keys":["f01","f02","f03"]},
}
SAMPLES = 10  # twice per arm in A-B-B-A order; nearest rank p95 of 20
REPEATS = 2


def quant(values):
    return {"p50":round(statistics.median(values),2),
            "p95":round(sorted(values)[math.ceil(.95*len(values))-1],2)}


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        value=datetime(2026,12,29,16,30,tzinfo=ZoneInfo("Europe/Moscow"))
        return value.astimezone(tz) if tz else value.replace(tzinfo=None)


async def guard(conn):
    actual=await conn.fetchrow("SELECT current_database(), session_user, current_setting('server_version_num')::int")
    assert tuple(actual)[:2]==("sales_bench_fixture","sales_bench") and 170000<=actual[2]<180000


async def seed(checkout):
    import asyncpg
    conn=await asyncpg.connect(DB)
    try:
        await guard(conn)
        # Named schema must not exist; refuse to change existing data.
        async with conn.transaction():
            await conn.execute("""
                CREATE SCHEMA report_bench;
                SET LOCAL search_path TO report_bench;
                CREATE TABLE users(user_id bigint PRIMARY KEY,full_name text,position text);
                CREATE TABLE restaurants(key text PRIMARY KEY,name text NOT NULL,address text,sort int,
                    territory_manager_id bigint,force_status text DEFAULT 'open');
            """)
            for name in ("002_create_sales_tables.sql","004_sales_order_type_settings.sql",
                         "036_sales_iiko_pilot.sql","040_sales_iiko_unknown_metrics.sql"):
                await conn.execute((checkout/"database"/name).read_text())
            await conn.execute("""
                INSERT INTO restaurants(key,name) SELECT 'f'||lpad(n::text,2,'0'),'Точка '||n
                    FROM generate_series(1,18)n;
                INSERT INTO restaurants VALUES ('office','Офис',NULL,NULL,NULL,'open'),
                    ('closed','Закрыта',NULL,NULL,NULL,'closed');
                INSERT INTO sales_order_type_settings(id,mapping) VALUES (1,
                    '{"P1":"Зал","P2":"Доставка","P3":"Приложение","P4":"Киоск"}');
                INSERT INTO sales_imports(restaurant_key,filename,file_path,status,processed_at)
                    SELECT key, d::date::text,'synthetic','completed',timestamptz '2026-12-29 12:00Z'
                    FROM restaurants CROSS JOIN generate_series(date '2026-10-28',date '2026-12-29',interval '1 day')d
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
                -- Exercise incomplete discount evidence without deleting turnover and
                -- distinguish known zero turnover from a point with no rows.
                UPDATE sales_records SET extra_data=extra_data-'iiko_hour_discount_contribution'
                    WHERE restaurant_key='f03' AND sale_date=date '2026-11-21' AND payment_method='P1';
                UPDATE sales_records SET total_amount=0 WHERE restaurant_key='f17';
                CREATE TABLE fixture_day_discount AS
                    SELECT restaurant_key,sale_date,SUM(total_amount) sales,COUNT(*) n,
                           COUNT(COALESCE((extra_data->>'reported_discount')::numeric,
                                          (extra_data->>'iiko_hour_discount_contribution')::numeric)) n_discount,
                           SUM(COALESCE((extra_data->>'reported_discount')::numeric,
                                        (extra_data->>'iiko_hour_discount_contribution')::numeric)) discounts
                      FROM sales_records GROUP BY restaurant_key,sale_date;
                ALTER TABLE fixture_day_discount ADD PRIMARY KEY(restaurant_key,sale_date);
                ANALYZE fixture_day_discount;
                ANALYZE restaurants; ANALYZE sales_records; ANALYZE sales_iiko_snapshots; ANALYZE sales_imports;
            """)
            assert await conn.fetchval("SELECT count(*) FROM sales_records")==19*63*6*4
    finally:
        await conn.close()


async def monthly_projection(conn, body, authoritative):
    """Lab-only read-model experiment; never substitutes a response in the HTTP route."""
    # Keys must come from the already authorized actual reference response. A real
    # service must bind its scope and versions to the portal, never trust client keys.
    scope=[r["key"] for r in authoritative["restaurants"]]
    old=authoritative["discount_month"]
    from datetime import date
    starts=[date.fromisoformat(old[k]) for k in ("start","previous_start")]
    ends=[date.fromisoformat(old[k]) for k in ("end","previous_end")]
    before=time.perf_counter()
    rows=await conn.fetch("""
        SELECT restaurant_key,
               sum(n) FILTER (WHERE sale_date BETWEEN $2 AND $3) cur_n,
               sum(sales) FILTER (WHERE sale_date BETWEEN $2 AND $3) cur_sales,
               sum(n_discount) FILTER (WHERE sale_date BETWEEN $2 AND $3) cur_known,
               sum(discounts) FILTER (WHERE sale_date BETWEEN $2 AND $3) cur_discounts,
               sum(n) FILTER (WHERE sale_date BETWEEN $4 AND $5) old_n,
               sum(sales) FILTER (WHERE sale_date BETWEEN $4 AND $5) old_sales,
               sum(n_discount) FILTER (WHERE sale_date BETWEEN $4 AND $5) old_known,
               sum(discounts) FILTER (WHERE sale_date BETWEEN $4 AND $5) old_discounts
          FROM fixture_day_discount
         WHERE restaurant_key=ANY($1::text[]) AND (sale_date BETWEEN $2 AND $3 OR sale_date BETWEEN $4 AND $5)
         GROUP BY restaurant_key
    """,scope,starts[0],ends[0],starts[1],ends[1])
    per_key={r["restaurant_key"]:r for r in rows}
    pairs={"cur":[0,0],"old":[0,0]}
    matched=0
    expected={r["key"]:r for r in old["restaurants"]}
    assert set(expected)==set(scope)
    for k in scope:
        r=per_key.get(k)
        both=True
        for arm,field in (("cur","current"),("old","previous")):
            present=r is not None and r[arm+"_n"] is not None
            sales=r[arm+"_sales"] if present else None
            disc=r[arm+"_discounts"] if present else None
            complete=present and r[arm+"_known"]==r[arm+"_n"] and disc is not None
            value=None if not present else {"discount_share":float(disc/sales) if complete and sales>0 else None}
            assert value==expected[k][field], (k,field)
            both=both and complete and sales>=0
        if both:
            matched+=1
            for arm in pairs:
                pairs[arm][0]+=r[arm+"_sales"];pairs[arm][1]+=r[arm+"_discounts"]
    assert matched==old["matched"] and len(scope)==old["total"]
    for arm,field in (("cur","current"),("old","previous")):
        sales,disc=pairs[arm]
        assert old[field]==(float(disc/sales) if sales>0 else None)
    if "restaurant_keys" not in body:
        assert matched==16 and expected["f03"]["previous"]=={"discount_share":None}
        assert expected["f17"]["current"]=={"discount_share":None} and expected["f18"]["current"] is None
    return {"projection_rows":len(rows),"projection_ms":1000*(time.perf_counter()-before)}


async def collect(checkout):
    import asyncpg
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from routes import sales,portal_sales,portal_session
    metrics={}
    class Trace:
        def __init__(self,conn): self.conn=conn
        def __getattr__(self,method):
            original=getattr(self.conn,method)
            if method not in {"fetch","fetchrow","fetchval"}: return original
            async def wrapped(sql,*args,**kw):
                before=time.perf_counter()
                data=await original(sql,*args,**kw)
                duration=(time.perf_counter()-before)*1000
                n=len(data) if method=="fetch" else int(data is not None)
                metrics["queries"]+=1
                metrics["db_rows"]+=n
                metrics["db_roundtrip_ms"]+=duration
                if "AS independent_checks" in sql and "GROUP BY 1, 2, 3" in sql:
                    metrics["detail_queries"]+=1
                    metrics["detail_rows"]+=n
                    metrics["detail_ms"]+=duration
                    if tuple(map(str,args[:2])) in {("2026-12-01","2026-12-29"),("2026-11-01","2026-11-29")}:
                        metrics["month_queries"]+=1
                        metrics["month_rows"]+=n
                        metrics["month_ms"]+=duration
                return data
            return wrapped
    class Pool:
        @asynccontextmanager
        async def acquire(self): yield Trace(conn)
    conn=await asyncpg.connect(DB)
    try:
        await guard(conn)
        await conn.execute("SET search_path=report_bench; SET statement_timeout='15s'; SET TIME ZONE 'UTC'; SET default_transaction_read_only=on")
        identities={}
        cookie="m."+"q"*43
        owner={"user_id":81,"is_super_admin":True,"is_admin":True,"position":"Руководитель проекта"}
        secret=portal_session._portal_secret()
        identities[portal_session._session_db_key(cookie,secret)]=81
        app=web.Application()
        portal_sales.register_sales(app,checkout/"frontend")
        headers={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,
                 "Cookie":f"{portal_session.PORTAL_COOKIE_NAME}={cookie}"}
        endpoint="/api/portal/sales/overview"
        async with TestClient(TestServer(app)) as client:
            # Only central session storage is a synthetic test double. Origin,
            # cookie binding, staff policy, restaurant scope, HTTP+SQL are real.
            with patch.object(portal_session,"_sync_get_session_user",side_effect=identities.get), \
                 patch.object(portal_session,"_sync_get_user",side_effect=lambda u:owner if u==81 else None), \
                 patch.object(sales.db,"get_pool",return_value=Pool()),patch.object(sales,"datetime",Clock):
                async def run(body,h=None,expected=200):
                    metrics.clear()
                    metrics.update(Counter({k:0 for k in ("queries","db_rows","db_roundtrip_ms","detail_queries","detail_rows","detail_ms","month_queries","month_rows","month_ms")}))
                    before=time.perf_counter()
                    async with client.post(endpoint,json={"mobile_summary":True,"channel":"all",**body},
                                           headers=headers if h is None else h) as r:
                        raw=await r.read()
                        elapsed=1000*(time.perf_counter()-before)
                        assert r.status==expected,(r.status,raw[:200])
                        assert "no-store" in r.headers["Cache-Control"]
                    value=json.loads(raw)
                    digest=hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                    return dict(metrics,elapsed_ms=elapsed,bytes=len(raw),digest=digest),value
                results={}
                for name,body in CASES.items():
                    warm,v=await run(body)
                    assert v["has_data"] and v["turnover"]>0
                    points={r["key"] for r in v["restaurants"]}
                    assert len(points)==(3 if "restaurant_keys" in body else 18)
                    assert not points & {"closed","office"}
                    results[name]=[]
                    for _ in range(SAMPLES):
                        row,_=await run(body)
                        assert row["digest"]==warm["digest"]
                        results[name].append(row)
                # Separate post-measurement workload: single already-built monthly
                # projection; not added to HTTP elapsed time and no implied speedup.
                for name,body in CASES.items():
                    _,actual=await run(body)
                    for item in results[name]:
                        item.update(await monthly_projection(conn,body,actual))
                for key in ("closed","office"):
                    await run({"period":"1d","restaurant_key":key},expected=403)
                _,empty=await run({"period":"7d","restaurant_key":"f18"})
                assert not empty["has_data"] and empty["turnover"] is None
                await run({"period":"7d"},h={**headers,"Origin":"https://other.invalid"},expected=401)
                identities.clear()
                await run({"period":"7d"},expected=401)
                return results
    finally:
        await conn.close()


def compare(inputs):
    reports=[json.loads(p.read_text()) for p in inputs]
    assert [r["sha"] for r in reports]==[BASE,CANDIDATE,CANDIDATE,BASE]
    final={}
    for case in CASES:
        aggregate={}
        all_samples=[s for r in reports for s in r["ranges"][case]]
        assert len({s["digest"] for s in all_samples})==1, ("HTTP semantic regression",case)
        for sha,arm in ((BASE,"base"),(CANDIDATE,"candidate")):
            samples=[s for r in reports if r["sha"]==sha for s in r["ranges"][case]]
            assert len(samples)==SAMPLES*REPEATS
            aggregate[arm]={key:quant([s[key] for s in samples]) for key in samples[0] if key!="digest"}
        # Structural work and semantic invariants are gating; wall clock is evidence, never assumed.
        assert aggregate["candidate"]["queries"]["p50"]==aggregate["base"]["queries"]["p50"]-2
        assert aggregate["base"]["detail_queries"]["p50"]==4
        assert aggregate["candidate"]["detail_rows"]["p50"]==aggregate["base"]["detail_rows"]["p50"]
        assert aggregate["base"]["month_queries"]["p50"]==2
        assert aggregate["base"]["month_rows"]["p50"]==((3 if case=="7d_selected" else 17)*56*6*4)
        assert aggregate["candidate"]["projection_rows"]["p95"] <= (3 if case=="7d_selected" else 18)
        aggregate["p95_reduction_pct"]=round(100*(1-aggregate["candidate"]["elapsed_ms"]["p95"]/aggregate["base"]["elapsed_ms"]["p95"]),1)
        final[case]=aggregate
    return {"source_rows":19*63*6*4,"active_points":18,"samples_per_arm_range":SAMPLES*REPEATS,
            "baseline":BASE,"candidate":CANDIDATE,"ranges":final}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["seed","collect","compare"]);p.add_argument("paths",type=Path,nargs="+")
    a=p.parse_args()
    if a.command=="compare":
        print("SALES_CORE_GROUP_EVIDENCE="+json.dumps(compare(a.paths),sort_keys=True));sys.exit()
    checkout=a.paths[0].resolve()
    sha=subprocess.check_output(["git","-C",str(checkout),"rev-parse","HEAD"],text=True).strip()
    assert sha in (BASE,CANDIDATE)
    # No configurable target, production URL or credentials, even when called manually.
    assert os.environ.get("DATABASE_URL")==DB and os.environ.get("SALES_GROUP_FIXTURE")=="1"
    if a.command=="seed":
        assert sha==BASE
        asyncio.run(seed(checkout))
    else:
        sys.path.insert(0,str(checkout))
        os.environ[MODE]="1" if sha==CANDIDATE else "0"
        os.environ["WOKKER_PORTAL_SESSION_SECRET"]="ab"*32
        a.paths[1].write_text(json.dumps({"sha":sha,"ranges":asyncio.run(collect(checkout))}))
