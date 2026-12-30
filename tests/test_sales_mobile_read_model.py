"""Actual mobile portal API calculation parity and timing, disposable PG only."""
import asyncio
from collections import Counter
from contextlib import nullcontext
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
from tests.labs.sales_read_model import compact_projection as model
from utils.sales_check_values import ALL_CHECKS,PAYMENT_CHECKS,IIKO_HOUR_CHECKS
from utils import sales_portal_discount_month as month_kernel

ROOT=Path(__file__).resolve().parents[1]
DSN="postgresql://sales_ci:ci-only@127.0.0.1:5432/sales_test"

def test_immutable_compact_sales_model_actual_http(monkeypatch,capsys):
    if os.getenv("SALES_MOBILE_READ_MODEL_FIXTURE")!="1":
        pytest.skip("isolated PG17 only")
    fence=None; dsn=DSN
    if os.getenv("SALES_HISTORY_FENCE_HTTP")=="1":
        from tests.labs.sales_history_fence import http_fixture
        dsn=http_fixture.DSN; fence=http_fixture.FencedHistory()
    assert os.getenv("SALES_TEST_DSN")==dsn and os.getenv("DATABASE_URL")==dsn
    end=date(2026,12,29)
    start=end-timedelta(days=60 if fence else 180)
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
        # Exact structures/counts/nulls; only float sum ordering may differ at
        # tiny sub-cent/ratio precision. All integer counts compare exactly.
        assert equal_month(a[1],b[1])
    async def scenario():
        conn=await asyncpg.connect(dsn)
        schema="public" if fence else "sales_agg_fixture_"+uuid4().hex
        client=None
        reader=None
        try:
            target=await conn.fetchrow("SELECT current_database() AS db,current_setting('server_version_num')::int AS version")
            assert target["db"]==dsn.rsplit("/",1)[1] and 170000<=target["version"]<180000
            if fence: await fence.setup(conn)
            else: await conn.execute(f'CREATE SCHEMA "{schema}"; SET search_path TO "{schema}"')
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
                WHERE restaurant_key='perf-04' AND sale_date >= '2026-12-01';
                UPDATE sales_records SET extra_data=jsonb_set(extra_data,'{check_count}','999')
                WHERE restaurant_key='perf-02' AND sale_date='2026-12-25'
                  AND payment_method='Cash' AND extra_data->>'opening_hour'='12'
            """)
            count=await conn.fetchval("SELECT count(*) FROM sales_records")
            assert count==20*((end-start).days+1)*48
            await conn.execute("ANALYZE sales_records; ANALYZE sales_iiko_snapshots; SET statement_timeout='10s'")
            # Build immutable disposable model from canonical persisted facts.
            # The fixture source revision is explicit; real writers must advance
            # their durable source revision on every correction/replacement.
            version,revision=uuid4(),uuid4()
            scope=keys+["empty"]
            await conn.execute("""
                CREATE TABLE model_version(version uuid PRIMARY KEY,source_revision uuid NOT NULL,
                    first_day date NOT NULL,last_day date NOT NULL,points text[] NOT NULL,ready boolean NOT NULL);
                CREATE TABLE model_groups(version uuid NOT NULL,basis text NOT NULL,
                    restaurant_key text NOT NULL,day date NOT NULL,payment_method text,
                    row_count bigint,sales numeric,check_rows bigint,checks numeric,
                    discount_rows bigint,discounts numeric,payment_check_rows bigint,payment_checks numeric,
                    iiko_day_incomplete boolean,confirmed_partial_checks numeric);
                CREATE INDEX model_groups_scope ON model_groups(version,basis,day,restaurant_key)
            """)
            if fence: await fence.install(conn)
            normal_reconcile=sales.reconcile_stored_channel_groups
            normal_coverage=sales._channel_receipt_coverage
            mapping={"Cash":"Зал","Delivery":"Доставка","App":"Приложение","Kiosk":"Киоск"}
            async def build(target,version,revision,start,end,scope,publish=None):
                raw_count=compact_count=0
                async with target.transaction(isolation="repeatable_read"):
                    await target.execute("INSERT INTO model_version VALUES($1,$2,$3,$4,$5,false)",version,revision,start,end,scope)
                    for basis in ("all","payment"):
                        checks=ALL_CHECKS if basis=="all" else PAYMENT_CHECKS
                        discount="(sr.extra_data::jsonb->>'reported_discount')::numeric"
                        if basis=="all":discount=f"COALESCE({discount},(sr.extra_data::jsonb->>'iiko_hour_discount_contribution')::numeric)"
                        raw=await target.fetch(f"""
                            SELECT sr.payment_method AS payment_method,sr.sale_date AS day,
                                CASE WHEN (sr.extra_data::jsonb->>'opening_hour') ~ '^(?:[0-9]|1[0-9]|2[0-3])$'
                                  THEN (sr.extra_data::jsonb->>'opening_hour')::int END AS hour,
                                SUM(sr.total_amount) AS sales,COUNT(*) AS row_count,COUNT({checks}) AS check_rows,
                                SUM({checks}) AS checks,COUNT({discount}) AS discount_rows,SUM({discount}) AS discounts,
                                0 AS guest_rows,NULL AS guests,sr.restaurant_key,
                                COUNT({PAYMENT_CHECKS}) AS payment_check_rows,SUM({PAYMENT_CHECKS}) AS payment_checks,
                                COUNT(*) FILTER(WHERE snap.import_id IS NOT NULL OR sr.extra_data::jsonb ? 'iiko_hour_checks_contribution') AS iiko_rows,
                                COUNT({IIKO_HOUR_CHECKS}) AS independent_rows,SUM({IIKO_HOUR_CHECKS}) AS independent_checks
                            FROM sales_records sr LEFT JOIN sales_iiko_snapshots snap
                              ON snap.restaurant_key=sr.restaurant_key AND snap.sale_date=sr.sale_date AND snap.import_id=sr.import_id
                            WHERE sr.sale_date >= $1 AND sr.sale_date <= $2 AND sr.restaurant_key=ANY($3::text[])
                            GROUP BY 1,2,3,sr.restaurant_key
                        """,start,end,scope)
                        projected=model.compact(raw,payment_basis=basis=="payment")
                        raw_count+=len(raw);compact_count+=len(projected)
                        original=normal_reconcile(raw,["Cash","Delivery","App","Kiosk"] if basis=="payment" else None)
                        assert model.coverage(projected,mapping)==normal_coverage(original,mapping)
                        await target.copy_records_to_table("model_groups",records=[
                            (version,basis,r["restaurant_key"],r["day"],r["payment_method"],r["row_count"],r["sales"],
                             r["check_rows"],r["checks"],r["discount_rows"],r["discounts"],r["payment_check_rows"],r["payment_checks"],
                             r["iiko_day_incomplete"],r["confirmed_partial_checks"]) for r in projected],
                            columns=("version","basis","restaurant_key","day","payment_method","row_count","sales","check_rows","checks",
                                     "discount_rows","discounts","payment_check_rows","payment_checks","iiko_day_incomplete","confirmed_partial_checks"))
                        del raw,projected,original
                    if fence: await fence.pin(target,version)
                    await target.execute("UPDATE model_version SET ready=true WHERE version=$1",version)
                    if publish: await publish(target,version,revision)
                return raw_count,compact_count
            build_start=time.perf_counter()
            raw_count,compact_count=await build(conn,version,revision,start,end,scope)
            build_ms=(time.perf_counter()-build_start)*1000
            await conn.execute("ANALYZE model_groups")
            if fence: await conn.execute("RESET ROLE")
            await conn.execute("CREATE ROLE fixture_model_reader LOGIN PASSWORD 'fixture_model_only' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT")
            await conn.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO fixture_model_reader')
            await conn.execute("GRANT SELECT ON model_version,model_groups TO fixture_model_reader")
            if fence: await fence.grant(conn)
            reader=await asyncpg.connect(dsn.replace("sales_ci:ci-only","fixture_model_reader:fixture_model_only"),
                server_settings={"search_path":schema,"default_transaction_read_only":"on"})
            assert not await reader.fetchval("SELECT has_table_privilege('sales_records','SELECT')")
            assert not await reader.fetchval("SELECT has_table_privilege('model_groups','INSERT,UPDATE,DELETE')")
            rebuilder=None
            active=[False];served=[]
            async def read_model(basis,first,after,points):
                if type(points) is not list or not set(points)<=set(scope) or first<start or after>end+timedelta(days=1):
                    raise RuntimeError("model scope/window unqualified")
                async with reader.transaction(isolation="repeatable_read",readonly=True):
                    ref=(version,revision,scope,start,end)
                    if rebuilder: ref=await rebuilder.get_ref(reader,points,first,after,ref)
                    ver,rev,expected_points,min_day,max_day=ref
                    v=await reader.fetchrow("SELECT source_revision,first_day,last_day,points,ready FROM model_version WHERE version=$1",ver)
                    if v is None or v["source_revision"]!=rev or not v["ready"] or v["points"]!=expected_points or v["first_day"]!=min_day or v["last_day"]!=max_day:
                        if fence: http_fixture.hold()
                        raise RuntimeError("model source revision changed")
                    if fence: proof=await fence.verify(reader,ver,basis,first,after,points)
                    rows=await reader.fetch("""SELECT restaurant_key,day,payment_method,NULL::int AS hour,row_count,sales,
                        check_rows,checks,discount_rows,discounts,0 AS guest_rows,NULL::numeric AS guests,
                        payment_check_rows,payment_checks,iiko_day_incomplete,confirmed_partial_checks
                        FROM model_groups WHERE version=$1 AND basis=$2 AND day >= $3 AND day < $4
                        AND restaurant_key=ANY($5::text[]) ORDER BY day,restaurant_key,payment_method""",ver,basis,first,after,points)
                    if fence and Counter((r["restaurant_key"],r["day"]) for r in rows)!=proof:
                        http_fixture.hold()
                served.append(len(rows))
                return [{**dict(r),"_fixture_compact":True} for r in rows]
            class Proxy:
                def __getattr__(self,name):return getattr(conn,name)
                async def fetch(self,sql,*args,**kwargs):
                    # Only the existing exact summary-group SELECT in a full-day
                    # window. Single-day/cutoff and all other queries stay Core.
                    if (active[0] and (not fence or fence.accepted) and "AS independent_rows" in sql and "AS guest_rows" in sql
                        and "GROUP BY 1, 2, 3, sr.restaurant_key" in sql
                        and len(args)==3 and type(args[0]) is date and (args[1]-args[0]).days>1):
                        basis="all" if f"COUNT({ALL_CHECKS}) AS check_rows" in sql else "payment"
                        expected=ALL_CHECKS if basis=="all" else PAYMENT_CHECKS
                        if f"COUNT({expected}) AS check_rows" not in sql:
                            raise RuntimeError("unqualified model query")
                        try:
                            return await read_model(basis,*args)
                        except web.HTTPServiceUnavailable:
                            if rebuilder: await rebuilder.hint(reader,args[2],args[0],args[1])
                            raise
                        except asyncpg.PostgresError:
                            if fence: http_fixture.hold()
                            raise
                    return await conn.fetch(sql,*args,**kwargs)
            class Pool:
                @asynccontextmanager
                async def acquire(self):yield Proxy()
            def reconcile(groups,channel_methods=None,*,other=False):
                if groups and all(r.get("_fixture_compact",False) for r in groups):
                    return model.select(groups,channel_methods,other=other)
                return normal_reconcile(groups,channel_methods,other=other)
            def coverage(groups,mapping,*,incomplete_points=()):
                if groups and all(r.get("_fixture_compact",False) for r in groups):
                    return model.coverage(groups,mapping,incomplete_points=incomplete_points)
                return normal_coverage(groups,mapping,incomplete_points=incomplete_points)
            monkeypatch.setattr(sales.db,"get_pool",lambda app:Pool())
            monkeypatch.setattr(sales,"datetime",Clock)
            monkeypatch.setattr(sales,"reconcile_stored_channel_groups",reconcile)
            monkeypatch.setattr(sales,"_channel_receipt_coverage",coverage)
            monkeypatch.setenv(month_kernel.MODE,"1")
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
                active[0]=on
                served.clear()
                captured=[]
                ts=time.perf_counter()
                async with fence.request(conn,reader,body,on,end) if fence else nullcontext():
                    with conn.query_logger(captured.append):
                        async with client.post(path,json=body) as response:
                            value=await response.json()
                            status=response.status
                        await asyncio.sleep(0)
                return status,value,(time.perf_counter()-ts)*1000,captured,list(served)
            if fence:
                from tests.labs.sales_history_fence.rebuild_fixture import Rebuilder, exercise_rebuild
                rebuilder=Rebuilder(dsn,build,end,keys[6])
                await rebuilder.install(conn,version,revision)
                try:
                    await exercise_rebuild(conn,run,end,keys[6],version,rebuilder,parity)
                finally:
                    await rebuilder.close()
                    rebuilder=None
                await http_fixture.exercise(conn,run,end,keys,version,parity)
                return
            report={}
            for days in (7,30,90):
                body={"period":"custom","date_from":(end-timedelta(days=days)).isoformat(),
                      "date_to":(end-timedelta(days=1)).isoformat(),"mobile_summary":True,"restaurant_keys":keys}
                a=await run(body,False);b=await run(body,True)
                parity(a,b);assert a[0]==200
                assert len(b[4])==2 and not a[4]
                assert len(a[3])-len(b[3])==2
                assert b[1]["discount_month"]==a[1]["discount_month"]
                samples={False:[],True:[]}
                for i in range(5):
                    for mode in ([False,True] if i%2==0 else [True,False]):
                        result=await run(body,mode)
                        parity(result,a)
                        samples[mode].append(result[2])
                report[str(days)]={"baseline":timing(samples[False]),"candidate":timing(samples[True]),
                    "baseline_core_queries":len(a[3]),"candidate_core_queries":len(b[3]),"model_rows":sum(b[4])}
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
            # Explicit source correction invalidates the immutable generation.
            async with conn.transaction():
                await conn.execute("UPDATE sales_records SET total_amount=total_amount+1 WHERE id=(SELECT min(id) FROM sales_records)")
                await conn.execute("UPDATE model_version SET source_revision=$1 WHERE version=$2",uuid4(),version)
            with pytest.raises(RuntimeError,match="revision changed"):
                await read_model("all",start,end,keys)
            with capsys.disabled():
                print("SALES_MOBILE_READ_MODEL_BENCHMARK="+json.dumps({"source_rows":count,"points":18,
                    "build_ms":round(build_ms,2),"raw_groups_both_bases":raw_count,"compact_groups_both_bases":compact_count,
                    "samples":5,"ranges":report},sort_keys=True))
        finally:
            if client:await client.close()
            if reader:await reader.close()
            await conn.execute("RESET statement_timeout; RESET search_path")
            if not fence:
                await conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
                await conn.execute("DROP ROLE IF EXISTS fixture_model_reader")
            # The entire fenced database belongs to the disposable service.
            await conn.close()
    asyncio.run(scenario())
