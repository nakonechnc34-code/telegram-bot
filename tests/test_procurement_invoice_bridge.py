"""Loopback HTTP, actual session and PG, forced disconnection, explicit manual review."""
import asyncio
import base64
import os
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4,UUID

import pytest
from aiohttp.test_utils import TestClient,TestServer
from tests.invoice_examples import DIR,SAMPLES,transcript
from tests.procurement_invoice_http_lab import app_for,fixture_lab,headers
from utils.invoice_bridge.client import Bridge,Store,Loopback,RemoteError,ref,exact_reply
from utils.invoice_bridge.contract import (SINGLE,THREE,SETS,encode,validate,identify,
                                           compare_sandbox,MODE,BOUND)

PG=pytest.mark.skipif(not os.environ.get("PROCUREMENT_TEST_DSN"),reason="isolated PostgreSQL required")
API="/api/portal/order-invoices/"


class Tokens:
    """Process-local test double. No crypto claims."""
    def __init__(self):
        self.items={}

    def __call__(self,data,decrypt):
        if decrypt:
            return self.items[data]
        token=uuid4().bytes
        self.items[token]=data
        return token


def fixture(seq):
    return SAMPLES[next(k for k,v in SETS.items() if v==seq)]


def proof(pages):
    return [encode(p) for p in pages]


def test_complete_invoice():
    result=validate(transcript(THREE),THREE)
    assert (result["number"],result["date"],len(result["items"]),result["total"])==("УЧ-00081","2026-12-10",5,"192.19")
    assert result["items"][2]["sku"]=="0007" and result["items"][2]["amount"]=="13.55"
    assert compare_sandbox(result,None)=="нет учебной выгрузки"
    assert compare_sandbox(result,deepcopy(result))=="совпало"
    assert compare_sandbox(result,{**result,"total":"0.00"})=="расхождение"


@pytest.mark.parametrize("index,key,value",[(1,"count","7"),(2,"index","1"),(1,"date","10.12.2025"),
    (1,"supplier","Другая"),(2,"number","УЧ-0008I"),(0,"date","31.02.2026"),(0,"subtotal","73,61"),
    (1,"carry","73"),(1,"running","87.16"),(1,"rows",[]),(2,"total","192.20"),(2,"warehouse","???")])
def test_bad_leaf(index,key,value):
    data=transcript(THREE)
    data[index][key]=value
    with pytest.raises(ValueError):
        validate(data,THREE)


@pytest.mark.parametrize("key,value",[(0,"Я-009"),(1,"???"),(2,"-"),(3,""),(4,"0"),(4,"3.0001"),(5,"NaN"),(6,"13.54")])
def test_bad_item(key,value):
    data=transcript(THREE)
    data[1]["rows"][0][key]=value
    with pytest.raises(ValueError):
        validate(data,THREE)


def test_images_pinned():
    a,b,c=fixture(THREE)
    for wrong in [(c,b,a),(a,a,c),(a,b),(a,b,c+b" "),(b,),()]:
        with pytest.raises(ValueError):
            identify(wrong)


def test_stale_local(tmp_path):
    store=Store(tmp_path,Tokens())
    j=dict(lease=str(uuid4()),job_id=str(uuid4()),restaurant=BOUND,linked=True,sha256=identify(fixture(THREE)))
    a=store.save(dict(job=j,phase="review",receipt=None,pages=transcript(THREE),schema=MODE))
    store.save(a)
    with pytest.raises(ValueError):
        store.save(a)
    assert len(store.records())==1
    assert "УЧ-00081".encode() not in store.path.read_bytes()


@PG
def test_offline_loop(tmp_path):
    async def case():
        async with fixture_lab() as (pool,lab,supplier,batch), TestClient(TestServer(app_for(lab))) as c:
            await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
            async def post(op,body,status=200,who=3,scope=None):
                h=headers(who)
                if scope:
                    h["X-Invoice-Scope"]=scope
                async with c.post(API+op,json=body,headers=h) as r:
                    assert r.status==status,(r.status,await r.text())
                    return (await r.json()).get("data")

            def upload(seq,rest="a"):
                return dict(restaurant=rest,supplier=supplier,request_id=str(uuid4()),
                            pages=[base64.b64encode(x).decode() for x in fixture(seq)])

            class Wire(Loopback):
                drop=None
                def request(self,op,data):
                    result=super().request(op,data)
                    if self.drop==op:
                        self.drop=None
                        raise ConnectionResetError
                    return result

            wire=Wire(c.server.port)
            protect=Tokens()
            def restart():
                return Bridge(Store(tmp_path,protect),wire,DIR)
            bridge=restart()
            async def call(fn,*args,**kw):
                return await asyncio.to_thread(fn,*args,**kw)

            await post("bundle",upload(THREE,"b"),403)
            await post("bundle",upload(THREE),403,scope="other")
            await post("bundle",upload(THREE,"b"),who=4)
            assert await call(bridge.receive) is None
            b={**upload(THREE),"batch":batch,"revision":7}
            for bad in (b["pages"][:2],b["pages"][::-1],b["pages"][:1]*3,["ZmFrZQ=="]):
                await post("bundle",{**b,"pages":bad},400)
            one,two=await asyncio.gather(post("bundle",b),post("bundle",b))
            assert one["document_id"]==two["document_id"] and one["created"]!=two["created"]
            await post("bundle",{**b,"partial":True},409)
            assert not (await post("bundle",{**b,"request_id":str(uuid4())}))["created"]
            wire.drop="take"
            with pytest.raises(ConnectionResetError):
                await call(bridge.receive)
            assert not bridge.store.records()
            wire.drop="received"
            with pytest.raises(ConnectionResetError):
                await call(bridge.receive)
            bridge=restart()
            item,=bridge.store.records()
            assert item["phase"]=="stored" and item["job"]["job_id"]==one["document_id"]
            item=await call(bridge.reconcile,item)
            assert item["phase"]=="review" and item["job"]["linked"]
            before=await post("list",{"restaurant":"a"})
            assert before["documents"][0]["state"]=="manual_review" and not before["documents"][0]["review"]
            old=lab.repo.clock()
            lab.repo.clock=lambda:old+timedelta(seconds=150)
            pages=transcript(THREE)
            with pytest.raises(ValueError):
                await call(bridge.send,item,pages,approved=True)
            with pytest.raises(ValueError):
                await call(bridge.send,item,pages,marks=proof(pages))
            # Correct arithmetic alone is insufficient. Independent reference catches wrong unit or omitted transfer.
            for bad in ("unit","carry"):
                wrong=deepcopy(pages)
                if bad=="unit":
                    wrong[1]["rows"][0][3]="шт"
                else:
                    wrong[1]["carry"]=""
                with pytest.raises(RemoteError) as error:
                    await call(bridge.send,item,wrong,approved=True,marks=proof(wrong))
                assert error.value.status==400
                item,=bridge.store.records()
                assert item["phase"]=="review"
            wire.drop="review"
            with pytest.raises(ConnectionResetError):
                await call(bridge.send,item,pages,approved=True,marks=proof(pages))
            bridge=restart()
            uncertain,=bridge.store.records()
            assert uncertain["phase"]=="uncertain"
            with pytest.raises(ValueError):
                await call(bridge.send,uncertain,pages,approved=True,marks=proof(pages))
            done=await call(bridge.reconcile,uncertain)
            assert done["phase"]=="returned"
            replay={**ref(done),"approved":True,"pages":pages}
            assert (await call(wire.request,"review",replay))["receipt"]==done["receipt"]
            changed=deepcopy(replay)
            changed["pages"][1]["date"]="10.12.2026"
            for change in (changed,{**replay,"lease":str(uuid4())}):
                with pytest.raises(RemoteError) as error:
                    await call(wire.request,"review",change)
                assert error.value.status==409
            data=await post("list",{"restaurant":"a"})
            review=data["documents"][0]["review"]
            assert review["comparison"]=="different" and review["total"]=="192.19"
            assert review["accounting"]=="off" and "receipt" not in review
            assert not (await post("list",{"restaurant":"b"},who=4))["documents"][0]["review"]
            await post("list",{"restaurant":"a"},403,who=4)
            await post("bundle",upload(SINGLE))
            man=await call(bridge.receive)
            assert not man["job"]["linked"]
            pages=transcript(SINGLE)
            await pool.execute("UPDATE procurement_invoice_grants SET enabled=false WHERE user_id=3")
            with pytest.raises(RemoteError):
                await call(bridge.send,man,pages,approved=True,marks=proof(pages))
            await post("list",{"restaurant":"a"},403)
            assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_jobs WHERE review IS NOT NULL")==1
            assert await pool.fetchval("SELECT attempts FROM procurement_invoice_jobs WHERE document_id=$1",UUID(one["document_id"]))==1
    asyncio.run(case())


@PG
def test_order_change_and_expired_media(tmp_path):
    async def case():
        async with fixture_lab() as (pool,lab,supplier,batch), TestClient(TestServer(app_for(lab))) as c:
            await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
            bridge=Bridge(Store(tmp_path,Tokens()),Loopback(c.server.port),DIR)
            raw=base64.b64encode(fixture(SINGLE)[0]).decode()
            b=dict(batch=batch,revision=7,restaurant="a",supplier=supplier,request_id=str(uuid4()),pages=[raw])
            async with c.post(API+"bundle",json=b,headers=headers()) as r:
                assert r.status==200
            item=await asyncio.to_thread(bridge.receive)
            await pool.execute("UPDATE procurement_batches SET revision=8")
            with pytest.raises(RemoteError):
                await asyncio.to_thread(bridge.transport.request,"status",ref(item))
            await pool.execute("UPDATE procurement_batches SET revision=7")
            now=lab.repo.clock()
            lab.repo.clock=lambda:now+timedelta(hours=1)
            with pytest.raises(RemoteError):
                await asyncio.to_thread(bridge.transport.request,"status",ref(item))
    asyncio.run(case())


@pytest.mark.parametrize("op,raw",[
    ("take",b'{"job":null,"posted":false,"fixture":true,"images":[]}'),
    ("take",b'{"job":null,"job":null,"posted":false,"fixture":true}'),
    ("take",b'{"posted":false,"fixture":true}'),
    ("received",b'{"received":1,"posted":false,"fixture":true}'),
    ("received",b'{"received":true,"posted":true,"posted":false,"fixture":true}'),
    ("review",b'{"receipt":null,"posted":false,"fixture":true}'),
    ("status",b'{"receipt":NaN,"posted":false,"fixture":true}'),
    ("status",b'{"receipt":"wrong","posted":false,"fixture":true}'),
    ("status",b'{"receipt":null,"posted":false,"fixture":true,"unexpected":1}')])
def test_exact_worker_response_rejects_ambiguous_shape(op,raw):
    with pytest.raises(ValueError):
        exact_reply(op,raw)


def test_exact_worker_response_positive_shapes():
    def reply(op,**data):
        return exact_reply(op,encode(dict(data,posted=False,fixture=True)))
    assert reply("take",job=None)["job"] is None
    assert reply("received",received=True)["received"] is True
    assert reply("status",receipt=None)["receipt"] is None
    assert reply("review",receipt="a"*64)["receipt"]=="a"*64
