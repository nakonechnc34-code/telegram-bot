"""Actual mobile portal API calculation parity and timing, disposable PG only."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime,date,timedelta
import json
import math
import os
from pathlib import Path
import statistics
import time
from uuid import uuid4
from zoneinfo import ZoneInfo
import asyncpg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from routes import sales,portal_sales
from utils import sales_portal_discount_month as kernel

ROOT=Path(__file__).resolve().parents[1]
DSN="postgresql://sales_ci:ci-only@127.0.0.1:5432/sales_test"

def test_discount_month_off_by_default(monkeypatch):
    monkeypatch.delenv(kernel.MODE,raising=False)
    assert not kernel.enabled()

def test_portal_discount_month_real_api_benchmark(monkeypatch,capsys):
    if os.getenv("SALES_PORTAL_DISCOUNT_MONTH_FIXTURE")!="1":
        pytest.skip("isolated PG17 only")
    assert os.getenv("SALES_TEST_DSN")==DSN and os.getenv("DATABASE_URL")==DSN
    end=date(2026,12,29)
    start=end-timedelta(days=180)
    keys=[f"perf-{i:02}" for i in range(18)]
    owner={"user_id":1,"is_super_admin":True,"is_admin":True,"position":"Руководитель проекта"}
    class Clock(datetime):
        @classmethod
        def now(cls,tz=None):
            value=datetime(2026,12,29,16,0,tzinfo=ZoneInfo("Europe/Moscow"))
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)
    def timing(values):
        return {"p50_ms":round(statistics.median(values),2),"p95_ms":round(sorted(values)[math.ceil(.95*len(values))-1],2)}
    def equal_month(a,b):
        if type(a) is not type(b):
            if isinstance(a,(int,float)) and isinstance(b,(int,float)):
                return math.isclose(a,b,abs_tol=1e-10,rel_tol=1e-10)
            return False
        if isinstance(a,dict):return a.keys()==b.keys() and all(equal_month(a[k],b[k]) for k in a)
        if isinstance(a,list):return len(a)==len(b) and all(equal_month(x,y) for x,y in zip(a,b))
        if isinstance(a,float):return math.isclose(a,b,abs_tol=1e-10,rel_tol=1e-10)
        return a==b
    def parity(a,b):
        assert a[0]==b[0]
        if a[0]!=200:assert a[1]==b[1];return
        x,y=dict(a[1]),dict(b[1])
        ma=x.pop("discount_month",None);mb=y.pop("discount_month",None)
        assert x==y
        assert equal_month(ma,mb),(ma,mb)
    async def scenario():
        conn=await asyncpg.connect(DSN)
        schema="sales_agg_fixture_"+uuid4().hex
        client=None
        try:
            target=await conn.fetchrow("SELECT current_database() AS db,current_setting('server_version_num')::int AS version")
            assert target["db"]=="sales_test" and 170000<=target["version"]<180000
            await conn.execute(f'CREATE SCHEMA "{schema}"; SET search_path TO "{schema}"')
            await conn.execute("""
                CREATE TABLE restaurants (key text PRIMARY KEY, name text NOT NULL,
                    address text,sort integer,territory_manager_id bigint,force_status text DEFAULT 'open');
                CREATE TABLE users(user_id bigint PRIMARY KEY,full_name text,position text);
                CREATE TABLE control_guest_identity_history(user_id bigint NOT NULL,full_name text NOT NULL,
                    login text NOT NULL,PRIMARY KEY(user_id,full_name,login));
            """)
            for filename in ("002_create_sales_tables.sql","004_sales_order_type_settings.sql",
                "023_sales_daily_plans.sql","036_sales_iiko_pilot.sql","040_sales_iiko_unknown_metrics.sql",
                "041_sales_hall_plans.sql","049_sales_plan_hall_methods.sql"):
                await conn.execute((ROOT/"database"/filename).read_text())
            await conn.execute("INSERT INTO users VALUES(1,'Owner','Руководитель проекта'),(2,'Hidden','тайный гость')")
            await conn.executemany("INSERT INTO restaurants(key,name,territory_manager_id) VALUES($1,$1,$2)",
                [(k,2 if i==0 else 1) for i,k in enumerate(keys)])
            await conn.execute("INSERT INTO restaurants(key,name,force_status) VALUES('closed','Closed','closed'),('office','Офис','open'),('empty','Empty','open')")
            await conn.execute("INSERT INTO sales_order_type_settings(id,mapping) VALUES(1,$1::jsonb)",
                json.dumps({"Cash":"Зал","Delivery":"Доставка","App":"Приложение","Kiosk":"Киоск"},ensure_ascii=False))
            await conn.execute("""
                INSERT INTO sales_imports(restaurant_key,filename,file_path,status,processed_at)
                SELECT r.key,d::date::text,'synthetic','completed',now()
                FROM restaurants r CROSS JOIN generate_series($1::date,$2::date,interval '1 day') d
                WHERE r.key<>'empty'
            """,start,end)
            await conn.execute("""
                INSERT INTO sales_iiko_snapshots(restaurant_key,sale_date,import_id,fingerprint,observed_at)
                SELECT restaurant_key,filename::date,id,repeat('a',64)||':'||repeat('b',64)||':'||repeat('c',64),now()
                FROM sales_imports
            """)
            await conn.execute("""
                INSERT INTO sales_records(import_id,restaurant_key,sale_date,quantity,total_amount,payment_method,extra_data)
                SELECT i.id,i.restaurant_key,i.filename::date,NULL,
                  (h*10+p*25+0.01)::numeric,(ARRAY['Cash','Delivery','App','Kiosk'])[p],
                  jsonb_build_object('opening_hour',h,'check_count',p,
                  'iiko_hour_checks_contribution',CASE WHEN p=1 THEN 10 ELSE 0 END,
                  'iiko_hour_discount_contribution',CASE WHEN p=1 THEN '1.01' ELSE '0.00' END)
                FROM sales_imports i CROSS JOIN generate_series(9,20) h CROSS JOIN generate_series(1,4) p
            """)
            # Explicit monthly controls: missing prior discount, known zero,
            # negative current net sales, plus closed/office/empty scope.
            await conn.execute("""
                UPDATE sales_records SET extra_data=extra_data-'iiko_hour_discount_contribution'
                WHERE restaurant_key='perf-03' AND sale_date='2026-11-05';
                UPDATE sales_records SET total_amount=0 WHERE restaurant_key='perf-17';
                UPDATE sales_records SET total_amount=-abs(total_amount)
                WHERE restaurant_key='perf-04' AND sale_date >= '2026-12-01'
            """)
            count=await conn.fetchval("SELECT count(*) FROM sales_records")
            assert count==20*181*48
            await conn.execute("ANALYZE sales_records; ANALYZE sales_iiko_snapshots; SET statement_timeout='10s'")
            class Pool:
                @asynccontextmanager
                async def acquire(self):yield conn
            monkeypatch.setattr(sales.db,"get_pool",lambda app:Pool())
            monkeypatch.setattr(sales,"datetime",Clock)
            # Actual registered portal HTTP route and policy, synthetic central
            # identity only; real portal session/revoke is covered separately.
            current=[owner]
            async def session(request):return current[0]
            monkeypatch.setattr(portal_sales,"get_portal_session_user",session)
            app=web.Application()
            portal_sales.register_sales(app,ROOT)
            client=TestClient(TestServer(app))
            await client.start_server()
            path="/api/portal/sales/overview"
            async def run(body,on):
                monkeypatch.setenv(kernel.MODE,"1" if on else "0")
                captured=[]
                ts=time.perf_counter()
                with conn.query_logger(captured.append):
                    async with client.post(path,json=body) as response:
                        value=await response.json()
                        status=response.status
                    await asyncio.sleep(0)
                return status,value,(time.perf_counter()-ts)*1000,captured
            report={}
            for days in (7,30,90):
                body={"period":"custom","date_from":(end-timedelta(days=days)).isoformat(),
                      "date_to":(end-timedelta(days=1)).isoformat(),"mobile_summary":True,"restaurant_keys":keys}
                a=await run(body,False);b=await run(body,True)
                parity(a,b);assert a[0]==200
                assert len(a[3])-len(b[3])==1
                assert len([q for q in b[3] if "AS period" in q.query and "AS discounts" in q.query])==1
                # Missing prior discount and negative current point excluded;
                # known zero participates in paired coverage but its ratio is null.
                month=b[1]["discount_month"]
                assert month["matched"]==16 and month["total"]==18
                rows={p["key"]:p for p in month["restaurants"]}
                assert rows["perf-03"]["previous"]["discount_share"] is None
                assert rows["perf-17"]["current"]["discount_share"] is None
                samples={False:[],True:[]}
                for i in range(5):
                    for mode in ([False,True] if i%2==0 else [True,False]):
                        result=await run(body,mode)
                        parity(result,a)
                        samples[mode].append(result[2])
                report[str(days)]={"baseline":timing(samples[False]),"candidate":timing(samples[True]),
                    "baseline_queries":len(a[3]),"candidate_queries":len(b[3])}
            for body in ({"period":"1d","mobile_summary":True,"restaurant_keys":keys},
                         {"period":"7d","channel":"kiosk","mobile_summary":True,"restaurant_keys":keys[:3]},
                         {"period":"7d","restaurant_key":"empty","mobile_summary":True},
                         {"period":"7d","restaurant_key":"closed","mobile_summary":True},
                         {"period":"7d","restaurant_key":"office","mobile_summary":True},
                         {"period":"7d","mobile_summary":True,"restaurant_keys":keys+["empty"]},
                         {"period":"7d"}):
                a=await run(body,False);b=await run(body,True);parity(a,b)
            current[0]=None
            assert (await run({"period":"7d"},True))[0]==401
            current[0]={"user_id":3,"is_admin":False,"position":"Сотрудник"}
            assert (await run({"period":"7d"},True))[0]==403
            with capsys.disabled():
                print("SALES_PORTAL_DISCOUNT_MONTH_BENCHMARK="+json.dumps({"rows":count,"points":18,"samples":5,"ranges":report},sort_keys=True))
        finally:
            if client:await client.close()
            await conn.execute("RESET statement_timeout; RESET search_path")
            await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            await conn.close()
    asyncio.run(scenario())
