"""Offline procurement read-side witness on a dedicated PG17 database.

Actual portal Orders registration and operation() for setup/history/form/
territory_queue/summary; never invoice Lab, supplier bearer or write actions.
No production grant or new runtime endpoint. Ordinary order data scope remains
the existing server's actor/territory policy, not database per-actor RLS.
"""
import asyncio
import json
import os
from pathlib import Path
import secrets
import stat
import sys
import tempfile

import aiohttp
from aiohttp import web
import asyncpg
import pytest


DSN="postgresql://ci:ci@127.0.0.1:5432/orders_reader_ci"
READER="orders_ci_reader"
SCHEMA="orders_reader_ci"
ACTIONS={"setup","history","form","territory_queue","summary"}
PREFIX="/api/portal/orders/"
# Trusted literal projection contract from the exact selected SQL paths.
# Deliberately omit worker/actor audit columns, raw supplier token hashes,
# final_snapshot/send actor, contacts, payment or other module data.
PROJECTIONS={
    "users":"user_id,position,restaurant_key,additional_restaurant_keys,is_super_admin,is_fired",
    "restaurants":"key,name,territory_manager_id,sort,force_status",
    "procurement_suppliers":"id,name,template_id,archived_at,items,layout",
    "procurement_templates":"id,name",
    "procurement_batches":"id,territory_id,supplier_id,delivery_date,catalog,layout,replacement_for,finalized_at,shared_at,sent_at,revision",
    "procurement_orders":"batch_id,restaurant_key,restaurant_name,delivery_date,supplier_id,original,created_by_territory,cancelled_at,submitted_at",
    "procurement_adjustments":"batch_id,restaurant_key,revision,quantities,note,saved_at",
    "procurement_item_blocks":"supplier_id,sku",
    "procurement_template_routing":"template_id,default_supplier_id",
    "procurement_restaurant_suppliers":"restaurant_key,template_id,supplier_id",
}


async def provision(admin,password):
    from routes.procurement import ACTIVE

    assert await admin.fetchval("SELECT current_database()")=="orders_reader_ci"
    assert await admin.fetchval("SELECT current_user")=="ci"
    assert 170000<=int(await admin.fetchval("SHOW server_version_num"))<180000
    assert len(password)==64 and all(c in "0123456789abcdef" for c in password)
    # This database is disposable. Revocation of inherited PUBLIC privileges
    # requires separate catalog/dependency assessment before any live design.
    await admin.execute("""
        REVOKE USAGE,CREATE ON SCHEMA public FROM PUBLIC;
        REVOKE TEMPORARY,CREATE ON DATABASE orders_reader_ci FROM PUBLIC;
        CREATE ROLE orders_ci_view_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
        CREATE SCHEMA orders_reader_ci AUTHORIZATION orders_ci_view_owner;
        REVOKE ALL ON SCHEMA orders_reader_ci FROM PUBLIC;
        GRANT USAGE ON SCHEMA public TO orders_ci_view_owner;
    """)
    for table,cols in PROJECTIONS.items():
        await admin.execute(f"GRANT SELECT({cols}) ON public.{table} TO orders_ci_view_owner")
    await admin.execute(f"CREATE ROLE {READER} LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB "
                        "NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT")
    await admin.execute("SET ROLE orders_ci_view_owner")
    try:
        for table,cols in PROJECTIONS.items():
            suffix=""
            if table=="users":
                suffix=" WHERE NOT COALESCE(is_fired,FALSE) AND lower(btrim(COALESCE(position,''))) <> 'тайный гость'"
            elif table=="restaurants":
                suffix=" r WHERE "+ACTIVE
            # Keep procurement historical rows unchanged. Actor scope is
            # re-read by access() and filtered in the real selected handlers.
            await admin.execute(f"CREATE VIEW {SCHEMA}.{table} WITH (security_barrier=true) AS "
                                f"SELECT {cols} FROM public.{table}"+suffix)
            await admin.execute(f"GRANT SELECT ON {SCHEMA}.{table} TO {READER}")
        await admin.execute(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {READER}")
    finally:
        await admin.execute("RESET ROLE")
    await admin.execute("""
        GRANT CONNECT ON DATABASE orders_reader_ci TO orders_ci_reader;
        ALTER ROLE orders_ci_reader IN DATABASE orders_reader_ci SET search_path=orders_reader_ci,pg_catalog;
        ALTER ROLE orders_ci_reader IN DATABASE orders_reader_ci SET default_transaction_read_only=on;
    """)


async def verify_acl(reader,guest_id):
    role=await reader.fetchrow("""SELECT current_user,session_user,rolsuper,rolcreaterole,rolcreatedb,
        rolreplication,rolbypassrls,rolinherit,rolcanlogin FROM pg_roles WHERE rolname=current_user""")
    assert tuple(role)==(READER,READER,False,False,False,False,False,False,True)
    assert not await reader.fetchval("SELECT pg_has_role(current_user,'orders_ci_view_owner','MEMBER')")
    assert not await reader.fetchval("SELECT pg_has_role(current_user,'pg_read_all_data','MEMBER')")
    assert not await reader.fetchval("SELECT has_schema_privilege(current_user,'public','USAGE')")
    assert not await reader.fetchval("SELECT has_schema_privilege(current_user,'orders_reader_ci','CREATE')")
    assert not await reader.fetchval("SELECT has_database_privilege(current_user,current_database(),'TEMP')")
    assert await reader.fetchval("SHOW search_path")=="orders_reader_ci, pg_catalog"
    assert await reader.fetchval("SHOW default_transaction_read_only")=="on"
    assert not await reader.fetchval("SELECT EXISTS(SELECT 1 FROM users WHERE user_id=$1)",guest_id)
    for table,cols in PROJECTIONS.items():
        fields=await reader.fetch("""SELECT column_name FROM information_schema.columns
            WHERE table_schema=$1 AND table_name=$2""",SCHEMA,table)
        assert {r["column_name"] for r in fields}==set(cols.split(","))
    await reader.execute("SET default_transaction_read_only=off")
    for sql in (
        "SELECT * FROM public.users","SELECT * FROM public.web_sessions",
        "SELECT * FROM public.procurement_supplier_access","SELECT * FROM public.procurement_orders",
        "SELECT * FROM public.procurement_batches","SELECT * FROM public.procurement_catalog_audit",
        "SELECT * FROM public.procurement_receiving","SELECT * FROM public.control_checks",
        "SELECT * FROM public.control_guest_identity_history","SELECT * FROM public.timesheet_records",
        "SELECT * FROM public.sales_records","SET ROLE orders_ci_view_owner","SET ROLE ci",
        "UPDATE procurement_batches SET revision=revision+1","DELETE FROM procurement_orders",
        "INSERT INTO procurement_orders(batch_id) VALUES(1)","CREATE TABLE orders_reader_ci.forbidden (id int)",
        "CREATE TEMP TABLE forbidden_tmp (id int)",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await reader.execute(sql)
    schemas=await reader.fetch("""SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg_%'
        AND nspname <> 'information_schema' AND has_schema_privilege(current_user,oid,'USAGE')""")
    assert {r["nspname"] for r in schemas}=={SCHEMA}
    await reader.execute("SET default_transaction_read_only=on")


def test_orders_reader_pg17(monkeypatch):
    if not os.getenv("ORDERS_READER_PG17_DSN"):
        pytest.skip("Only disposable PG17 Orders reader CI")
    assert os.getenv("ORDERS_READER_PG17_DSN")==os.getenv("DATABASE_URL")==DSN
    assert os.getenv("CI")=="true"

    import db
    from config import DB_URL
    from routes import portal_session, portal_orders, portal_pilot, procurement

    assert DB_URL==DSN and "app" not in sys.modules
    secret=secrets.token_hex(32)
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET",secret)
    monkeypatch.setenv("WOKKER_PORTAL_PILOT","1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY","1")

    async def run():
        admin=await asyncpg.connect(DSN)
        reader_pool=None
        try:
            password=secrets.token_hex(32)
            await provision(admin,password)
            roles={
                "owner":(987101,"Администратор",True,True),
                "tu":(987102,"Территориальный управляющий",False,False),
                "foreign_tu":(987103,"Территориальный управляющий",False,False),
                "us":(987104,"Управляющий сменой",False,False),
                "foreign_us":(987105,"Управляющий сменой",False,False),
                "hr":(987106,"HR",True,False),
                "rp":(987107,"Руководитель проекта",True,False),
                "guest":(987108,"Тайный гость",False,False),
            }
            a,a2,missing,b,closed=("orders-ci-a","orders-ci-extra","orders-ci-missing",
                                   "orders-ci-b","orders-ci-closed")
            cookies={}
            day=procurement.today()
            catalog=json.dumps([{"sku":"RICE","name":"Рис","unit":"кг"},
                                {"sku":"OIL","name":"Масло","unit":"л"}])
            async with admin.transaction():
                for role,(uid,position,flag,owner) in roles.items():
                    await admin.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,is_super_admin)
                        VALUES($1,$2,$3,$4,$5,$6)""",uid,"CI "+role,"orders-ci-"+role,position,flag,owner)
                for point,territory in ((a,"tu"),(a2,"tu"),(missing,"tu"),(b,"foreign_tu"),(closed,"tu")):
                    await admin.execute("""INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                        VALUES($1,$1,$2,$3)""",point,roles[territory][0],
                        "temporarily_closed" if point==closed else "open")
                await admin.execute("""UPDATE users SET restaurant_key=$1,additional_restaurant_keys=$2::text[]
                    WHERE user_id=$3""",a,[a2,b,closed],roles["us"][0])
                await admin.execute("UPDATE users SET restaurant_key=$1 WHERE user_id=$2",b,roles["foreign_us"][0])
                for role,(uid,*_) in roles.items():
                    cookie=secrets.token_urlsafe(32)
                    cookies[role]=portal_session.PORTAL_COOKIE_NAME+"="+cookie
                    digest=portal_session._session_db_key(cookie,bytes.fromhex(secret))
                    await admin.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES($1,$2,NOW())",digest,uid)
                sid=await admin.fetchval("INSERT INTO procurement_suppliers(name,items) VALUES('CI supplier',$1::jsonb) RETURNING id",catalog)
                await admin.execute("INSERT INTO procurement_item_blocks(supplier_id,sku,changed_by) VALUES($1,'OIL',$2)",sid,roles["owner"][0])
                batches={}
                for actor in ("tu","foreign_tu"):
                    batches[actor]=await admin.fetchval("""INSERT INTO procurement_batches(territory_id,supplier_id,delivery_date,catalog)
                        VALUES($1,$2,$3,$4::jsonb) RETURNING id""",roles[actor][0],sid,day,catalog)
                for point,actor,manager,amount in ((a,"tu","us","2"),(a2,"tu","us","3"),(b,"foreign_tu","foreign_us","9")):
                    await admin.execute("""INSERT INTO procurement_orders(batch_id,supplier_id,delivery_date,restaurant_key,
                        restaurant_name,submitted_by,original) VALUES($1,$2,$3,$4,$4,$5,$6::jsonb)""",
                        batches[actor],sid,day,point,roles[manager][0],json.dumps({"RICE":amount}))
                await admin.execute("""INSERT INTO procurement_adjustments(batch_id,restaurant_key,revision,quantities,note,actor_id)
                    VALUES($1,$2,1,'{"RICE":"4"}','CI correction',$3)""",batches["tu"],a2,roles["tu"][0])
                await admin.execute("UPDATE procurement_batches SET revision=1 WHERE id=$1",batches["tu"])

            payload={"supplier":sid,"date":day.isoformat()}
            # Baseline actual operation() before changing only the async data
            # connection; read-only transaction catches side effects.
            cases=[
                ("owner","setup",{}),("tu","setup",{}),("us","setup",{}),
                ("us","history",{}),("foreign_us","history",{}),
                ("us","form",{**payload,"restaurant":a,"batch":str(batches["tu"])}),
                ("us","form",{**payload,"restaurant":a2,"batch":str(batches["tu"])}),
                ("tu","territory_queue",{"status":"all"}),
                ("foreign_tu","territory_queue",{"status":"all"}),
                ("tu","summary",{**payload,"batch":str(batches["tu"])}),
                ("foreign_tu","summary",{**payload,"batch":str(batches["foreign_tu"])}),
            ]
            async with admin.transaction(readonly=True):
                baseline=[await procurement.operation(admin,roles[role][0],action,body,from_portal=True)
                          for role,action,body in cases]
            async def stored_orders():
                return [await admin.fetchval(f"SELECT jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text) FROM {table} t")
                        for table in ("procurement_orders","procurement_batches","procurement_adjustments")]
            before=await stored_orders()
            reader_pool=await asyncpg.create_pool(dsn=DSN,user=READER,password=password,min_size=1,max_size=2)
            async with reader_pool.acquire() as reader:
                await verify_acl(reader,roles["guest"][0])
            monkeypatch.setattr(db,"get_pool",lambda app=None: reader_pool)

            peer=secrets.token_hex(32)
            @web.middleware
            async def private_peer(request,handler):
                if (request.method!="POST" or request.path not in {PREFIX+x for x in ACTIONS}
                        or request.query_string):
                    return web.Response(status=404)
                values=request.headers.getall("X-Orders-CI-Peer",[])
                if len(values)!=1 or not secrets.compare_digest(values[0],peer):
                    return web.Response(status=403)
                return await handler(request)

            app=web.Application(middlewares=[private_peer],client_max_size=8192)
            portal_orders.register_orders(app,Path("frontend"),portal_pilot.orders_allowed)
            assert "app" not in sys.modules and not app.cleanup_ctx and not app.on_shutdown
            runner=web.AppRunner(app,access_log=None)
            await runner.setup()
            try:
                with tempfile.TemporaryDirectory(prefix="orders-reader-ci-") as tmp:
                    socket=Path(tmp)/"reader.sock"
                    site=web.UnixSite(runner,str(socket))
                    await site.start()
                    os.chmod(socket,0o600)
                    assert stat.S_ISSOCK(socket.stat().st_mode) and stat.S_IMODE(socket.stat().st_mode)==0o600
                    assert runner.addresses==[str(socket)]
                    async with aiohttp.ClientSession(connector=aiohttp.UnixConnector(path=str(socket)),
                            cookie_jar=aiohttp.DummyCookieJar()) as client:
                        async def call(role,action,body,expected=200,*,no_peer=False,origin=None,path=None):
                            headers={"Host":portal_session.PORTAL_HOST,"Origin":origin or portal_session.PORTAL_ORIGIN,
                                "Sec-Fetch-Site":"same-origin","Cookie":cookies.get(role,"")}
                            if not no_peer:headers["X-Orders-CI-Peer"]=peer
                            async with client.post("http://unused"+(path or PREFIX+action),json=body,headers=headers,
                                    allow_redirects=False) as response:
                                data=await response.read()
                                assert response.status==expected,(role,action,response.status,expected)
                                if expected==200:
                                    assert response.headers["Cache-Control"]=="no-store"
                                    return json.loads(data)["data"]
                        await call("owner","setup",{},403,no_peer=True)
                        await call(None,"setup",{},401)
                        await call("owner","setup",{},401,origin="https://invalid.example")
                        for role in ("hr","rp"):
                            await call(role,"setup",{},403)
                        await call("guest","setup",{},401)
                        observed=[]
                        for (role,action,body),expected in zip(cases,baseline):
                            result=await call(role,action,body)
                            assert result==expected,(role,action)
                            observed.append(result)
                        assert {r["key"] for r in observed[2]["restaurants"]}=={a,a2}
                        assert {r["restaurant"] for r in observed[3]["orders"]}=={a,a2}
                        assert {r["restaurant"] for r in observed[4]["orders"]}=={b}
                        assert observed[6]["quantities"]=={"RICE":"4"}
                        assert observed[9]["totals"]=={"RICE":"6"}
                        assert {r["key"] for r in observed[9]["missing"]}=={missing}
                        await call("us","form",{**payload,"restaurant":b},403)
                        await call("us","form",{**payload,"restaurant":closed},403)
                        await call("us","form",{**payload,"restaurant":a,"batch":str(batches["foreign_tu"])},404)
                        await call("us","territory_queue",{},403)
                        await call("tu","history",{},403)
                        await call("tu","territory_queue",{"restaurant":b},403)
                        await call("tu","summary",{**payload,"batch":str(batches["foreign_tu"])},404)
                        await call("owner","summary",{**payload,"batch":str(batches["tu"])},403)
                        # No send/approve/write, supplier bearer, legacy or invoice path.
                        for action in ("submit","adjust","finalize","matrix_send","share","mark_sent","configure",
                                       "supplier","supplier_export","save_supplier_routes"):
                            await call("owner",action,{},404)
                        await call("owner","invoice",{},404,path="/api/portal/order-invoices/setup")
                        await call("owner","legacy",{},404,path="/api/orders/history")
                        # Additional restaurant assignment is rechecked in actual
                        # read transaction after territory moves; historical TU
                        # batch behavior is left unchanged, not broadened here.
                        await admin.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key=$2",
                                            roles["foreign_tu"][0],a2)
                        await call("us","form",{**payload,"restaurant":a2},403)
                        history=await call("us","history",{})
                        assert {r["restaurant"] for r in history["orders"]}=={a}
                        await admin.execute("DELETE FROM web_sessions WHERE user_id=$1",roles["tu"][0])
                        await call("tu","territory_queue",{},401)
            finally:
                await runner.cleanup()
            assert await stored_orders()==before
            assert "app" not in sys.modules
            print("PG17 Orders reader actual portal list/detail parity, scope/ACL and no order mutation verified")
        finally:
            # One ephemeral dedicated CI database/cluster; no production data.
            if reader_pool is not None:await reader_pool.close()
            await admin.close()
            db.close_pool()
    asyncio.run(run())
