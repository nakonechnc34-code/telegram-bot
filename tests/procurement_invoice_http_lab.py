"""Real portal-cookie helpers + disposable local PostgreSQL, synthetic-only."""
from contextlib import asynccontextmanager
from datetime import date
import base64,hashlib,json,os
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse
from uuid import uuid4
import asyncpg
from aiohttp import web
from psycopg2.pool import ThreadedConnectionPool
import db
from routes import portal_session,portal_orders
from routes.portal_pilot import orders_allowed
from routes.procurement_invoice_http import Lab,LAB_KEY
from utils.procurement_invoice_snapshot import Rehearsal,FixtureStorage,FIXTURE_DIGESTS

ROOT=Path(__file__).resolve().parents[1]
PHOTOS=json.loads((ROOT/"tests/fixtures/procurement_invoice_http_png.json").read_text())
COOKIE_SECRET="51"*32
COOKIES={3:"a"*43,4:"b"*43,5:"c"*43,6:"d"*43,1:"e"*43}
WORKER="w"*43
MIGRATIONS=("000_create_core_tables.sql","052_admin_office_employee.sql","054_supplier_orders.sql",
    "055_procurement_item_blocks.sql","057_procurement_dispatch.sql","058_mobile_staff_assignment.sql",
    "059_procurement_admin_workspace.sql","060_procurement_territory_matrix.sql",
    "061_procurement_order_cancellation.sql","062_procurement_replacement_orders.sql")

def headers(actor=3,*,host="wokkeruser.ru",origin="https://wokkeruser.ru"):
    return {"Host":host,"Origin":origin,"Sec-Fetch-Site":"same-origin",
            "Cookie":portal_session.PORTAL_COOKIE_NAME+"="+COOKIES[actor]}

def app_for(lab=None):
    app=web.Application()
    if lab is not None:app[LAB_KEY]=lab
    # Actual production Orders handler + actual portal cookie/role verifier.
    portal_orders.register_orders(app,ROOT/"frontend",orders_allowed)
    from tests.procurement_invoice_http_worker import register as worker_register
    worker_register(app,lab,PHOTOS)
    async def ready(_):return web.Response(text="fixture-ready")
    app.router.add_get("/_fixture_ready",ready)
    # Test-only entry: the real preseeded HMAC row is used via the real
    # __Host Secure/HttpOnly cookie helper. No CDP cookie injection, no live route.
    async def fixture_session(request):
        if lab is None or request.host!="localhost:8770":
            return web.Response(status=404)
        actor=int(request.match_info["actor"])
        response=web.HTTPFound("/portal-pilot/orders")
        return portal_session._set_cookie(response,COOKIES[actor],600)
    app.router.add_get(r"/_fixture_session/{actor:3|6}",fixture_session)
    # Only existing Orders assets on test server; invoice assets use actual auth-gated route.
    async def orders_asset(request):
        asset=request.match_info["asset"]
        return web.Response(text=(ROOT/"frontend"/("procurement."+asset)).read_text(),
            content_type="application/javascript" if asset=="js" else "text/css")
    app.router.add_get(r"/orders.{asset:js|css}",orders_asset)
    return app

@asynccontextmanager
async def fixture_lab():
    dsn=os.environ["PROCUREMENT_TEST_DSN"];target=urlparse(dsn)
    if target.hostname not in ("127.0.0.1","localhost","::1") or target.path!="/procurement_browser_test" or target.username!="procurement_ci":
        raise RuntimeError("Only disposable loopback procurement_browser_test")
    schema="procurement_invoice_test_"+uuid4().hex;admin=await asyncpg.connect(dsn)
    await admin.execute(f"CREATE SCHEMA {schema}");sync=None
    try:
        async with asyncpg.create_pool(dsn,min_size=1,max_size=5,server_settings={"search_path":schema}) as pool:
            for n in MIGRATIONS:await pool.execute((ROOT/"database"/n).read_text())
            await pool.execute((ROOT/"docs/sql/procurement-invoices-pilot.sql").read_text())
            await pool.execute("""INSERT INTO users(user_id,full_name,position,restaurant_key,is_super_admin)
                VALUES (1,'ТУ учебный','Территориальный управляющий','a',true),
                (2,'ТУ другой','Территориальный управляющий','b',false),
                (3,'УС А','Управляющий сменой','a',false),(4,'УС Б','Управляющий сменой','b',false),
                (5,'Сотрудник','Сотрудник','a',false),(6,'Без права','Управляющий сменой','a',false);
                INSERT INTO restaurants(key,name,territory_manager_id,force_status)
                VALUES ('a','Учебный ресторан А',1,NULL),('b','Чужая точка Б',2,NULL),
                ('office','Офис',1,NULL),('closed','Закрыта',1,'temporarily_closed');
                INSERT INTO procurement_invoice_grants VALUES(3,'a',true),(4,'b',true),(5,'a',true),(1,'a',true);
            """)
            items=[{"sku":"A","name":"Рис учебный","unit":"кг"},{"sku":"PRIVATE_OTHER","name":"Скрытый артикул","unit":"шт"}]
            template=await pool.fetchval("INSERT INTO procurement_templates(name,items,layout) VALUES ($1,$2::jsonb,$3::jsonb) RETURNING id",
                "Учебный бланк",json.dumps(items),"{}")
            supplier=await pool.fetchval("INSERT INTO procurement_suppliers(name,items,template_id) VALUES ($1,$2::jsonb,$3) RETURNING id",
                "Учебный поставщик",json.dumps(items),template)
            await pool.execute("INSERT INTO procurement_restaurant_suppliers(restaurant_key,template_id,supplier_id,changed_by) VALUES ('a',$1,$2,1),('b',$1,$2,2)",template,supplier)
            snapshot={"catalog":items,"orders":[{"key":"a","quantities":{"A":"2.500"}},
                        {"key":"b","quantities":{"PRIVATE_OTHER":"4"}}],"routing":{"b":{"phone":"OTHER_UNNEEDED"}}}
            day=date(2026,12,27)
            bid=await pool.fetchval("""INSERT INTO procurement_batches(territory_id,supplier_id,delivery_date,catalog,
                revision,final_snapshot,finalized_at,shared_at)
                VALUES (1,$1,$2,$3::jsonb,7,$4::jsonb,now(),now()) RETURNING id""",supplier,day,json.dumps(items),json.dumps(snapshot))
            for rest,qty,actor in (("a",{"A":"2.500"},3),("b",{"PRIVATE_OTHER":"4"},4)):
                await pool.execute("""INSERT INTO procurement_orders(batch_id,supplier_id,delivery_date,restaurant_key,restaurant_name,submitted_by,original)
                    VALUES ($1,$2,$3,$4,$4,$5,$6::jsonb)""",bid,supplier,day,rest,actor,json.dumps(qty))
            for actor,cookie in COOKIES.items():
                key=portal_session._session_db_key(cookie,bytes.fromhex(COOKIE_SECRET))
                await pool.execute("INSERT INTO web_sessions(token,user_id) VALUES ($1,$2)",key,actor)
            storage=FixtureStorage();obj={}
            for i,f in enumerate(PHOTOS):
                raw=base64.b64decode(f["base64"],validate=True)
                assert len(raw)==1024 and hashlib.sha256(raw).hexdigest()==f["sha256"]
                with patch.dict(FIXTURE_DIGESTS,{"http"+str(i):f["sha256"]}):
                    for rest in ("a","b"):obj[(rest,f["sha256"])]=storage.create("http"+str(i))
            from tests.invoice_examples import SAMPLES
            from utils.procurement_invoice_snapshot import FixtureObject
            from utils.invoice_bridge.contract import MIME,SETS,manifest
            for digest in SAMPLES:
                for rest in ("a","b"):
                    ref=uuid4()
                    storage._objects[ref]=FixtureObject(ref,digest,MIME,len(manifest(SETS[digest])))
                    obj[(rest,digest)]=ref
            lab=Lab(Rehearsal(storage,b"fixture"*8,WORKER),obj)
            # Real sync session/account functions use the exact same isolated schema.
            sync=ThreadedConnectionPool(1,3,dsn,options=f"-csearch_path={schema}")
            with (patch.object(db,"_pool",sync),patch.object(db,"_async_pool",pool),
                  patch.dict(os.environ,{"WOKKER_PORTAL_SESSION_SECRET":COOKIE_SECRET})):
                yield pool,lab,supplier,str(bid)
    finally:
        if sync is not None:sync.closeall()
        await admin.execute(f"DROP SCHEMA {schema} CASCADE");await admin.close()
