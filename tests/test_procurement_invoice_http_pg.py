"""Actual HTTP+portal session+PG17 queue. No live bytes or accounting."""
import asyncio,os
from uuid import uuid4
import pytest
from aiohttp.test_utils import TestClient,TestServer
from tests.procurement_invoice_http_lab import app_for,fixture_lab,headers,PHOTOS,WORKER
from utils.procurement_invoice_snapshot import Rehearsal,Denied,Conflict
from routes.procurement_invoice_http import Lab
PAGE="/portal-pilot/orders/invoices"
API="/api/portal/order-invoices/"

@pytest.mark.skipif(not os.environ.get("PROCUREMENT_TEST_DSN"),reason="isolated PostgreSQL required")
def test_portal_invoice_http_end_to_end():
    async def case():
        async with fixture_lab() as (pool,lab,supplier,batch):
            async def post(client,op,data,status=200,who=3,**h):
                async with client.post(API+op,json=data,headers=headers(who,**h)) as r:
                    assert r.status==status,(r.status,await r.text())
                    assert r.headers["Cache-Control"]=="no-store"
                    return (await r.json()).get("data")
            # No fixture context: normal portal has no link and route is unavailable.
            async with TestClient(TestServer(app_for())) as c:
                async with c.get("/portal-pilot/orders",headers=headers()) as r:
                    assert r.status==200 and 'href="'+PAGE+'"' not in await r.text()
                await post(c,"setup",{},404)
            async with TestClient(TestServer(app_for(lab))) as c:
                await post(c,"setup",{},403)
                async with c.get("/portal-pilot/orders",headers=headers()) as r:
                    assert r.status==200 and 'href="'+PAGE+'"' not in await r.text()
                await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
                async with c.get("/portal-pilot/orders",headers=headers()) as r:
                    assert r.status==200 and (await r.text()).count('href="'+PAGE+'"')==1
                async with c.get(PAGE,headers=headers()) as r:
                    assert r.status==200 and "Учебная очередь" in await r.text()
                assert await post(c,"setup",{})=={"restaurants":[{"key":"a","name":"Учебный ресторан А"}],"fixture":True}
                assert (await post(c,"setup",{},who=4))["restaurants"][0]["key"]=="b"
                for who in (1,5,6):await post(c,"setup",{},403,who=who)
                await post(c,"list",{"restaurant":"b"},403)
                await post(c,"setup",{},401,origin="https://attacker.example")
                await post(c,"setup",{},404,host="attacker.example")
                async with c.post(API+"setup",json={},headers={"Host":"wokkeruser.ru","Origin":"https://wokkeruser.ru","Authorization":"Bearer order_"+"x"*43}) as r:
                    assert r.status==401
                initial=await post(c,"list",{"restaurant":"a"})
                assert initial["orders"]==[{"batch":batch,"revision":7,"supplier":supplier,"supplier_name":"Учебный поставщик","date":"2026-12-27","positions":1,"photos":0}]
                assert "PRIVATE_OTHER" not in repr(initial) and "OTHER_UNNEEDED" not in repr(initial)
                data={"restaurant":"a","supplier":supplier,"request_id":str(uuid4()),"photo":PHOTOS[0]["base64"],
                      "batch":batch,"revision":7,"partial":True}
                await post(c,"attach",{**data,"photo":"A"*1368},400)
                await post(c,"attach",{**data,"restaurant":"b"},403)
                await post(c,"attach",{**data,"revision":6},409)
                await post(c,"attach",{**data,"actor_id":4},400)
                async with c.post(API+"attach",data="x"*9000,headers={**headers(),"Content-Type":"application/json"}) as r:assert r.status==413
                one,two=await asyncio.gather(post(c,"attach",data),post(c,"attach",data))
                assert one["document_id"]==two["document_id"] and sorted([one["created"],two["created"]])==[False,True]
                assert one["posted"] is two["posted"] is False
                await post(c,"attach",{**data,"partial":False},409)
                manual={"restaurant":"a","supplier":supplier,"request_id":str(uuid4()),"photo":PHOTOS[1]["base64"]}
                man=await post(c,"attach",manual)
                assert man["posted"] is False
                after=await post(c,"list",{"restaurant":"a"})
                assert after["orders"][0]["photos"]==1 and len(after["documents"])==2 and all(d["state"]=="queued" for d in after["documents"])
                by_id={doc["id"]:doc for doc in after["documents"]}
                assert by_id[one["document_id"]]["declared_partial"] is True
                assert by_id[man["document_id"]]["declared_partial"] is None
                await post(c,"list",{"restaurant":"a"},403,who=4)
                assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_documents")==2

            # Distinct controller with same fixture objects sees the durable journal.
            fresh=Rehearsal(lab.repo.storage,lab.repo.key,WORKER)
            async with TestClient(TestServer(app_for(Lab(fresh,dict(lab.objects))))) as c:
                assert (await post(c,"attach",data))["created"] is False
                async with pool.acquire() as conn,conn.transaction():lease=await fresh.poll(conn,WORKER)
                assert lease["sha256"] in {f["sha256"] for f in PHOTOS} and lease["byte_count"]==1024
                async with pool.acquire() as conn,conn.transaction():
                    assert await fresh.ack(conn,WORKER,lease["job_id"],lease["lease"],"needs_review")
                    assert await fresh.ack(conn,WORKER,lease["job_id"],lease["lease"],"needs_review")
                    assert await fresh.finish_review(conn,3,"a",lease["job_id"])
                with pytest.raises(Denied):fresh.post(lease["job_id"])
                async with pool.acquire() as conn,conn.transaction():
                    with pytest.raises(Conflict):await fresh.confirm_deleted(conn,WORKER,lease["job_id"],lease["fixture_object"])
                fresh.storage.delete(lease["fixture_object"])
                async with pool.acquire() as conn,conn.transaction():assert await fresh.confirm_deleted(conn,WORKER,lease["job_id"],lease["fixture_object"])
                assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_media WHERE state='deleted' AND object_ref IS NULL AND photo_sha IS NULL")==1
                replay=data if str(lease["job_id"])==one["document_id"] else manual
                assert (await post(c,"attach",replay))["created"] is False
                await pool.execute("UPDATE procurement_invoice_grants SET enabled=false WHERE user_id=3 AND restaurant_key='a'")
                await post(c,"list",{"restaurant":"a"},403)
                await pool.execute("DELETE FROM web_sessions WHERE user_id=3")
                await post(c,"setup",{},401)
    asyncio.run(case())

@pytest.mark.skipif(not os.environ.get("PROCUREMENT_TEST_DSN"),reason="isolated PostgreSQL required")
def test_rehearsal_ddl_wrong_schema_and_default_acl_rollback():
    from urllib.parse import urlparse
    import asyncpg
    from tests.procurement_invoice_http_lab import ROOT,MIGRATIONS
    async def case():
        dsn=os.environ["PROCUREMENT_TEST_DSN"];target=urlparse(dsn)
        assert target.hostname in ("127.0.0.1","localhost","::1") and target.path=="/procurement_browser_test" and target.username=="procurement_ci"
        schema="procurement_invoice_test_"+uuid4().hex;wrong="procurement_wrong_"+uuid4().hex
        role="invoice_default_acl_"+uuid4().hex[:20]
        conn=await asyncpg.connect(dsn)
        ddl=(ROOT/"docs/sql/procurement-invoices-pilot.sql").read_text()
        try:
            await conn.execute(f"CREATE SCHEMA {wrong}; CREATE SCHEMA {schema}; CREATE ROLE {role} NOLOGIN")
            await conn.execute(f"SET search_path={wrong}")
            with pytest.raises(asyncpg.RaiseError,match="wrong isolated"):
                await conn.execute(ddl)
            await conn.execute("ROLLBACK")
            assert await conn.fetchval("SELECT to_regclass('procurement_invoice_policy')") is None
            await conn.execute(f"SET search_path={schema}")
            for name in MIGRATIONS:await conn.execute((ROOT/"database"/name).read_text())
            for kind,priv in (("TABLES","SELECT"),("SEQUENCES","USAGE"),("FUNCTIONS","EXECUTE")):
                await conn.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT {priv} ON {kind} TO {role}")
                with pytest.raises(asyncpg.RaiseError,match="unexpected owner, RLS or ACL"):
                    await conn.execute(ddl)
                await conn.execute("ROLLBACK")
                assert await conn.fetchval("SELECT to_regclass('procurement_invoice_policy')") is None
                assert await conn.fetchval("SELECT count(*) FROM users")==0
                await conn.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} REVOKE {priv} ON {kind} FROM {role}")
            await conn.execute(ddl);await conn.execute(ddl)
            assert await conn.fetchval("SELECT enabled FROM procurement_invoice_policy") is False
        finally:
            await conn.execute("ROLLBACK")
            await conn.execute(f"DROP SCHEMA {schema} CASCADE; DROP SCHEMA {wrong} CASCADE; DROP ROLE {role}")
            await conn.close()
    asyncio.run(case())

@pytest.mark.skipif(not os.environ.get("PROCUREMENT_TEST_DSN"),reason="isolated PostgreSQL required")
def test_outbound_worker_http_exact_lease_and_readback():
    import hashlib
    from urllib.error import HTTPError
    from tests.procurement_invoice_http_worker import API as WORKER_API
    from tests.procurement_invoice_http_worker_client import Worker
    async def case():
        async with fixture_lab() as (pool,lab,supplier,batch):
            async with TestClient(TestServer(app_for())) as c:
                async with c.post(WORKER_API+"poll",json={}) as r:assert r.status==404
            async with TestClient(TestServer(app_for(lab))) as c:
                endpoint=str(c.make_url("/")).rstrip("/")
                worker=Worker(endpoint,WORKER)
                async def call(fn,*args):return await asyncio.to_thread(fn,*args)
                async def failure(fn,*args,status):
                    with pytest.raises(HTTPError) as err:await call(fn,*args)
                    assert err.value.code==status
                await failure(worker.poll,status=403)
                await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
                assert await call(worker.poll) is None
                await failure(Worker(endpoint,"x"*43).poll,status=401)
                for header in ("Origin","Cookie","Forwarded","X-Forwarded-For"):
                    async with c.post(WORKER_API+"poll",json={},headers={"Authorization":"Bearer "+WORKER,header:"test"}) as r:assert r.status==403
                for url in ("https://127.0.0.1:1234","http://example.org:1234","http://127.0.0.1:1234/remote","http://user@127.0.0.1:1234"):
                    with pytest.raises(ValueError):Worker(url,WORKER)
                async def attach(photo,*,linked=False):
                    body={"restaurant":"a","supplier":supplier,"request_id":str(uuid4()),"photo":photo["base64"]}
                    if linked:body.update(batch=batch,revision=7)
                    async with c.post(API+"attach",json=body,headers=headers()) as r:
                        assert r.status==200;return (await r.json())["data"]["document_id"]
                did=await attach(PHOTOS[0],linked=True)
                first=await call(worker.poll)
                assert first["job_id"]==did and first["link_status"]=="linked"
                assert first["order_witness"]["posted"] is False
                assert len(first["order_witness"]["items"])==1
                assert "fixture_object" not in first and "PRIVATE_OTHER" not in str(first)
                assert await call(worker.poll) is None
                await failure(worker.read,{**first,"lease":str(uuid4())},status=409)
                raw=await call(worker.read,first)
                assert hashlib.sha256(raw).hexdigest()==PHOTOS[0]["sha256"]
                with pytest.raises(ValueError):await call(worker.read,{**first,"sha256":"0"*64})
                assert await call(worker.ack_needs_review,first)
                assert await call(worker.ack_needs_review,first)
                await failure(worker.read,first,status=409)
                nextid=await attach(PHOTOS[1])
                second=await call(worker.poll)
                assert second["job_id"]==nextid and second["order_witness"] is None
                await pool.execute("UPDATE procurement_invoice_grants SET enabled=false WHERE user_id=3 AND restaurant_key='a'")
                await failure(worker.read,second,status=409)
                await failure(worker.ack_needs_review,second,status=409)
                assert await pool.fetchval("SELECT state FROM procurement_invoice_jobs WHERE document_id=$1",__import__("uuid").UUID(nextid))=="scope_changed"
                assert await pool.fetchval("SELECT state FROM procurement_invoice_media WHERE document_id=$1",__import__("uuid").UUID(nextid))=="delete_due"
    asyncio.run(case())
