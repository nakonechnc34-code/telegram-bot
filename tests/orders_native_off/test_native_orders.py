"""Original Orders exact native scope and ten-column-view read peer on disposable PG17."""
import asyncio,copy,json,os,secrets,sys
from pathlib import Path
import asyncpg,pytest
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"deploy/closed_portal_owner_off"))
from orders_read_contract import PROJECTIONS,PREFIX,SCOPE,validate
from orders_original_frontend import document,original,validate_assets
from employee_orders_peer_off import ReaderBinding,execute
from employee_orders_mount import OrdersMount,PAGE,READS,POSTS
from routes import portal_session as session,procurement
from utils.native_employee_pilot import NativeEmployeePilot
from original_reader_fixture import provision,verify_acl,PROJECTIONS as OLD

DSN="postgresql://ci:ci@127.0.0.1:5432/orders_reader_ci"
COOKIE="A"*43
HEAD={"Host":session.PORTAL_HOST,"Origin":session.PORTAL_ORIGIN,"Cookie":session.PORTAL_COOKIE_NAME+"="+COOKIE}

def test_original_exact_and_off():
    validate_assets();assert PROJECTIONS==OLD
    raw=document()
    assert '<meta name="wokker-portal" content="orders">' in raw
    assert raw.replace('<meta name="wokker-portal" content="orders">\n','',1).replace('<section id="login" class="card entry" hidden>','<section id="login" class="card entry">',1).replace('<script defer src="/orders/native-readonly-guard.js"></script>','',1)==original("procurement.html").decode()
    for path,body in ((PREFIX+"submit",{}),(PREFIX+"configure",{"action":"grant"}),(PREFIX+"configure",{"action":"catalog","supplier":1,"token":"x"})):
        with pytest.raises(ValueError):validate(path,body)
    with pytest.raises(ValueError):OrdersMount(object())

def test_native_pg(monkeypatch):
    if os.getenv("ORDERS_READER_PG17_DSN") is None and os.getenv("GITHUB_JOB") != "pg17":
        pytest.skip("requires dedicated disposable Orders PostgreSQL 17 fixture")
    assert os.getenv("CI")=="true" and os.getenv("ORDERS_READER_PG17_DSN")==os.getenv("DATABASE_URL")==DSN
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET","0123456789abcdef"*4)
    for k in ("WOKKER_PORTAL_PILOT","WOKKER_PORTAL_PRIMARY","WOKKER_NATIVE_EMPLOYEE_PILOT"):monkeypatch.setenv(k,"1")
    roles={"owner":(987101,"Администратор",True,True),"tu":(987102,"Территориальный управляющий",False,False),
           "foreign_tu":(987103,"Территориальный управляющий",False,False),"us":(987104,"Управляющий сменой",False,False),
           "hr":(987106,"HR",True,False),"guest":(987108,"Тайный гость",False,False)}
    def user(role):
        uid,pos,admin,owner=roles[role]
        return dict(user_id=uid,position=pos,is_admin=admin,is_super_admin=owner,is_fired=False,is_blocked=False,
                    permissions={},restaurant_key="orders-ci-a" if role=="us" else None,additional_restaurant_keys=[])
    async def run():
        admin=await asyncpg.connect(DSN);pool=None
        try:
            password=secrets.token_hex(32);await provision(admin,password)
            day=procurement.today();a,b="orders-ci-a","orders-ci-b"
            catalog=json.dumps([{"sku":"RICE","name":"Рис","unit":"кг"}])
            async with admin.transaction():
                for label,(uid,pos,flag,owner) in roles.items():
                    await admin.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,is_super_admin)
                        VALUES($1,$2,$3,$4,$5,$6)""",uid,"CI "+label,"orders-ci-"+label,pos,flag,owner)
                for key,territory in ((a,"tu"),("orders-ci-a2","tu"),(b,"foreign_tu")):
                    await admin.execute("INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES($1,$1,$2,'open')",key,roles[territory][0])
                await admin.execute("UPDATE users SET restaurant_key=$1 WHERE user_id=$2",a,roles["us"][0])
                tid=await admin.fetchval("INSERT INTO procurement_templates(name,items,layout) VALUES('CI template',$1::jsonb,'{}'::jsonb) RETURNING id",catalog)
                sid=await admin.fetchval("INSERT INTO procurement_suppliers(name,items,template_id) VALUES('CI supplier',$1::jsonb,$2) RETURNING id",catalog,tid)
                await admin.execute("INSERT INTO procurement_template_routing(template_id,default_supplier_id) VALUES($1,$2)",tid,sid)
                bid=await admin.fetchval("INSERT INTO procurement_batches(territory_id,supplier_id,delivery_date,catalog) VALUES($1,$2,$3,$4::jsonb) RETURNING id",roles["tu"][0],sid,day,catalog)
                await admin.execute("""INSERT INTO procurement_orders(batch_id,supplier_id,delivery_date,restaurant_key,restaurant_name,submitted_by,original)
                    VALUES($1,$2,$3,$4,$4,$5,'{"RICE":"2"}'::jsonb)""",bid,sid,day,a,roles["us"][0])
            db_oid=await admin.fetchval("SELECT oid::int8 FROM pg_database WHERE datname=current_database()")
            pool=await asyncpg.create_pool(host="127.0.0.1",port=5432,database="orders_reader_ci",user="orders_ci_reader",password=password,min_size=1,max_size=2)
            async with pool.acquire() as conn:await verify_acl(conn,roles["guest"][0])
            binding=ReaderBinding(db_oid,True);body={"supplier":sid,"date":day.isoformat()}
            cases=[("owner","setup",{}),("us","history",{}),("us","form",{**body,"restaurant":a}),
                ("tu","territory_queue",{"status":"all"}),("tu","summary",{**body,"batch":str(bid)}),
                ("us","supplier_choices",{"restaurant":a,"date":day.isoformat(),"detail":True}),
                ("tu","supplier_routes",{}),("owner","configure",{"action":"templates"}),("owner","configure",{"action":"catalog","supplier":sid})]
            before=await admin.fetchval("SELECT md5(string_agg(to_jsonb(o)::text,',' ORDER BY batch_id,restaurant_key)) FROM procurement_orders o")
            for role,action,args in cases:
                status,stamp,data=await execute(pool,binding,PREFIX+action,roles[role][0],args)
                assert status==200,(role,action,status)
                async with admin.transaction(readonly=action!="configure"):
                    expected=await procurement.operation(admin,roles[role][0],action,args,from_portal=True)
                assert data=={"data":expected},action
                assert len(stamp)==64
            for role,action,args in (("us","form",{**body,"restaurant":b}),("us","supplier_choices",{"restaurant":b,"date":day.isoformat()}),
                ("foreign_tu","summary",{**body,"batch":str(bid)}),("hr","setup",{}),("guest","setup",{}),("tu","configure",{"action":"catalog","supplier":sid})):
                status,_,_=await execute(pool,binding,PREFIX+action,roles[role][0],args)
                assert status in (403,404),(role,action,status)
            assert (await execute(pool,ReaderBinding(db_oid,False),PREFIX+"setup",roles["owner"][0],{}))[0]==503
            state={"user":user("tu"),"mode":""}
            backend=NativeEmployeePilot(lambda:None,lambda:None)
            monkeypatch.setattr(backend,"allowed",lambda:True)
            key=session._session_db_key(COOKIE,session._portal_secret())
            monkeypatch.setattr(backend,"session_user",lambda k:copy.deepcopy(state["user"]) if k==key else None)
            class Peer:
                calls=[]
                async def exchange(self,path,uid,body):
                    self.calls.append((path,uid))
                    result=await execute(pool,binding,path,uid,body)
                    if state["mode"]=="revoke" and path!=SCOPE:state["user"]=None
                    if state["mode"]=="scope" and path!=SCOPE:
                        await admin.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key='orders-ci-a2'",roles["foreign_tu"][0])
                    return result
            peer=Peer();mount=OrdersMount(peer,fixture_only=True)
            app=web.Application();app[session._EMPLOYEE_PILOT]=backend;mount.mount(app)
            async with TestClient(TestServer(app)) as client:
                assert (await client.get(PAGE,headers=HEAD)).status==200
                for path in READS:assert (await client.get(path,headers=HEAD)).status==200
                assert (await client.post(PREFIX+"territory_queue",headers=HEAD,json={"status":"all"})).status==200
                assert peer.calls[-1]==(SCOPE,roles["tu"][0])
                for path in (PREFIX+"submit",PREFIX+"finalize",PREFIX+"mark_sent","/api/orders/login","/api/portal/order-invoices/setup"):
                    assert (await client.post(path,headers=HEAD,json={})).status==404
                assert (await client.post(PREFIX+"configure",headers=HEAD,json={"action":"grant"})).status==400
                for mode,status in (("scope",403),("revoke",401)):
                    state.update(user=user("tu"),mode=mode)
                    assert (await client.post(PREFIX+"territory_queue",headers=HEAD,json={})).status==status
                    if mode=="scope":await admin.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key='orders-ci-a2'",roles["tu"][0])
                state.update(user=user("hr"),mode="")
                assert (await client.post(PREFIX+"setup",headers=HEAD,json={})).status==403
                state["user"]=None
                assert (await client.get(PAGE,headers=HEAD)).status==401
            assert await admin.fetchval("SELECT md5(string_agg(to_jsonb(o)::text,',' ORDER BY batch_id,restaurant_key)) FROM procurement_orders o")==before
        finally:
            if pool is not None:await pool.close()
            await admin.close()
    asyncio.run(run())
