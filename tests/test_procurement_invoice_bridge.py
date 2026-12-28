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


def test_offline_error_journal_is_bounded_and_contains_no_exception_text(tmp_path):
    class Offline:
        def request(self,*args):
            raise TimeoutError("УЧ-00081 token secret")

    store=Store(tmp_path,Tokens())
    for _ in range(101):
        store.record("stored")
    with pytest.raises(ValueError):
        store.record("УЧ-00081 token secret")
    with pytest.raises(TimeoutError):
        Bridge(store,Offline(),DIR).receive()
    events=store.events()
    assert len(events)==100 and events[0][1]=="offline"
    assert b"secret" not in store.path.read_bytes()
    assert not store.records()


def test_reconnect_before_commit_requires_fresh_manual_review(tmp_path):
    from tests.invoice_desktop_smoke import TestServer as Wire
    class Disconnect(Wire):
        def request(self,op,body):
            if op=="review":
                raise TimeoutError
            return super().request(op,body)

    wire=Disconnect()
    tokens=Tokens()
    client=Bridge(Store(tmp_path,tokens),wire,DIR)
    item=client.receive()
    pages=transcript(THREE)
    with pytest.raises(TimeoutError):
        client.send(item,pages,approved=True,marks=proof(pages))
    client=Bridge(Store(tmp_path,tokens),wire,DIR)
    assert client.reconnect()["review"]==1
    assert not any(client.reconnect().values())
    draft,=client.store.records()
    assert draft["receipt"] is None and draft["pages"]==pages
    with pytest.raises(ValueError):
        client.send(draft,pages,approved=True)
    assert wire.count==0


def test_wrong_receipt_cannot_clear_sealed_queue(tmp_path):
    from tests.invoice_desktop_smoke import TestServer as Wire
    class Mismatch(Wire):
        def request(self,op,body):
            if op in ("review","status"):
                return {"receipt":"1"*64}
            return super().request(op,body)

    client=Bridge(Store(tmp_path,Tokens()),Mismatch(),DIR)
    item=client.receive()
    with pytest.raises(ValueError):
        client.retake(item)
    with pytest.raises(ValueError):
        client.retake(item,confirmed=True)
    with pytest.raises(ValueError):
        client.reconnect()
    assert client.store.records()[0]["phase"]=="uncertain"


def test_read_only_field_hints_and_column_boundaries():
    from utils.invoice_bridge.recognition import hints,columns
    text=["Накладная № Т-902 от 27.12.2026","Поставщик: Учебный поставщик","Итого: 100,00"]
    assert hints([text]*4)==dict(number="Т-902",date="27.12.2026",supplier="Учебный поставщик",total="100,00")
    assert hints([text]*3)=={}
    assert hints([[]]*4)=={}
    assert hints([text]*3+[["Накладная N2 Т-902 от 27.12.2026",text[1],"Итого: 101,00"]])=={
        "supplier":"Учебный поставщик"}
    assert "total" not in hints([text+[text[2]]]*4)
    assert "date" not in hints([["Накладная № В-7 от 31.02.2026"]]*4)
    header="Артикул Наименование Фасовка Единица Количество Цена Сумма"
    item="A    Рис учебный    весовой    кг    2,500    40,00    100,00"
    assert list(columns([header,item]))[-1].split(";")==transcript(SINGLE)[0]["rows"][0]
    assert list(columns([item]))==[item]
    assert list(columns([header,"A Рис учебный весовой кг 2,500 40,00 100,00"]))[-1].count(";")==0


@pytest.mark.parametrize("key",["number","date","supplier","total","sku","qty","unit","amount","name","price"])
def test_accounting_deltas_never_copy_reference_values(key):
    from utils.invoice_bridge.contract import sandbox_checks
    result=validate(transcript(SINGLE),SINGLE)
    ref=deepcopy(result)
    (ref if key in ref else ref["items"][0])[key]="OTHER"
    report=sandbox_checks(result,{"iiko":{"test":ref}},"test")
    assert report=={"DocsInBox":{"state":"missing","fields":[]},"iiko":{"state":"different","fields":[key]}}
    ref["items"][0].pop("unit")
    assert sandbox_checks(result,{"iiko":{"test":ref}},"test")["iiko"]["state"]=="missing"


def test_order_checks_distinguish_quantity_supplier_date_and_unknown_unit():
    from utils.invoice_bridge.contract import order_checks
    result=validate(transcript(SINGLE),SINGLE)
    item={"sku":"A","name":"Рис учебный","unit":"кг","quantity_token":"2.300"}
    witness={"items":[item],"date":"2026-12-28"}
    delta=order_checks(result,witness,"Другой")
    assert delta=={"comparison":"different","order_issues":["supplier","date","qty"]}
    item["quantity_token"]="2,500 шт"
    assert order_checks(result,witness,"Другой")["comparison"]=="unknown"
    assert order_checks(result,None,result["supplier"])=={"comparison":"unlinked","order_issues":[]}


@PG
def test_unreadable_has_no_fields_no_post_and_no_duplicate(tmp_path):
    from utils.invoice_bridge.contract import BLANK
    async def case():
        async with fixture_lab() as (pool,lab,supplier,batch), TestClient(TestServer(app_for(lab))) as c:
            await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
            raw=base64.b64encode(fixture(BLANK)[0]).decode()
            b=dict(batch=batch,revision=7,restaurant="a",supplier=supplier,request_id=str(uuid4()),pages=[raw])
            async with c.post(API+"bundle",json=b,headers=headers()) as r:
                assert r.status==200
                did=(await r.json())["data"]["document_id"]
            bridge=Bridge(Store(tmp_path,Tokens()),Loopback(c.server.port),DIR)
            call=asyncio.to_thread
            item=await call(bridge.receive)
            bad={**ref(item),"approved":True,"pages":transcript(SINGLE)}
            for invalid in [bad,{**bad,"issue":"unreadable"},{**ref(item),"issue":"unknown"}]:
                with pytest.raises(RemoteError) as err:
                    await call(bridge.transport.request,"review",invalid)
                assert err.value.status==400
            req={**ref(item),"issue":"unreadable"}
            h={"Authorization":"Bearer "+"w"*43,"Content-Type":"application/json"}
            async with c.post("/_fixture_worker/invoices/review",
                    data=b'{"issue":"unknown",'+encode(req)[1:],headers=h) as r:
                assert r.status==400
            assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_jobs WHERE review IS NOT NULL")==0
            saved=await call(bridge.retake,item,confirmed=True)
            assert saved["phase"]=="retake"
            assert (await call(bridge.transport.request,"review",req))["receipt"]==saved["receipt"]
            async with c.post(API+"list",json={"restaurant":"a"},headers=headers()) as r:
                doc=(await r.json())["data"]["documents"][0]
                assert doc["id"]==did and doc["batch"]==batch
                assert doc["review"]=={"source":"rescan","issue":"unreadable","accounting":"off"}
            async with c.post(API+"bundle",json={**b,"request_id":str(uuid4())},headers=headers()) as r:
                assert (await r.json())["data"]["created"] is False
            assert await call(bridge.receive) is None
            b.update(request_id=str(uuid4()),pages=[base64.b64encode(fixture(SINGLE)[0]).decode()])
            async with c.post(API+"bundle",json=b,headers=headers()) as r:
                assert (await r.json())["data"]["created"] is True
            recovered=await call(bridge.receive)
            assert recovered["job"]["job_id"]!=did and recovered["job"]["linked"]
    asyncio.run(case())


# Regressions for exact HTTP framing: complete-looking JSON is not a complete
# HTTP message when Content-Length has not been fulfilled. No network is used;
# real stdlib HTTPResponse parses deterministic wire bytes in memory.
@pytest.mark.parametrize("op,payload",[
    ("take",{"job":None}),
    ("received",{"received":True}),
    ("status",{"receipt":"a"*64}),
    ("review",{"receipt":"a"*64}),
])
def test_loopback_requires_complete_http_message(monkeypatch,op,payload):
    import io
    import http.client
    from utils.invoice_bridge import client

    body=encode({"fixture":True,"posted":False,**payload})
    class Socket:
        def makefile(self,*args,**kwargs):
            return io.BytesIO(wire)
    class Connection:
        def __init__(self,*args,**kwargs):
            pass
        def request(self,*args,**kwargs):
            pass
        def getresponse(self):
            response=http.client.HTTPResponse(Socket())
            response.begin()
            return response
        def close(self):
            pass

    def message(declared):
        return (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                +b"Content-Length: "+str(declared).encode()+b"\r\n"
                +b"Connection: close\r\n\r\n"+body)

    monkeypatch.setattr(client,"HTTPConnection",Connection)
    wire=message(len(body))
    assert Loopback().request(op,{})=={"fixture":True,"posted":False,**payload}
    # A complete-looking JSON prefix, oversize length, duplicate length and
    # a chunked body (even well framed) are not valid fixed-fixture responses.
    broken=[
        message(len(body)+15),
        message(170001),
        message(len(body)).replace(b"Connection: close",b"Content-Length: 1\r\nConnection: close"),
        (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
         b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
         +format(len(body),"x").encode()+b"\r\n"+body+b"\r\n0\r\n\r\n"),
        (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
         b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
         +format(len(body),"x").encode()+b"\r\n"+body+b"\r\n"),
    ]
    for wire in broken:
        with pytest.raises((ValueError,http.client.IncompleteRead)):
            Loopback().request(op,{})


def test_truncated_review_receipt_remains_uncertain_until_status(monkeypatch,tmp_path):
    import io
    import hashlib
    import http.client
    from utils.invoice_bridge import client

    store=Store(tmp_path,Tokens())
    j=dict(lease=str(uuid4()),job_id=str(uuid4()),restaurant=BOUND,
           linked=True,sha256=identify(fixture(THREE)))
    pages=transcript(THREE)
    item=store.save(dict(job=j,phase="review",receipt=None,pages=pages,schema=MODE))
    calls=[]
    digest=None
    class Socket:
        def makefile(self,*args,**kwargs):
            return io.BytesIO(self.wire)
    class Connection:
        def __init__(self,*args,**kwargs):
            pass
        def request(self,method,path,body,**kwargs):
            nonlocal digest
            op=path.rsplit("/",1)[1]
            calls.append(op)
            if op=="review":
                digest=hashlib.sha256(body).hexdigest()
            result=encode({"fixture":True,"posted":False,"receipt":digest})
            declared=len(result)+(15 if op=="review" else 0)
            sock=Socket()
            sep=bytes([13,10])
            sock.wire=sep.join([b"HTTP/1.1 200 OK",b"Content-Type: application/json",
                b"Content-Length: "+str(declared).encode(),b"Connection: close",b"",result])
            self.socket=sock
        def getresponse(self):
            response=http.client.HTTPResponse(self.socket)
            response.begin()
            return response
        def close(self):
            pass

    monkeypatch.setattr(client,"HTTPConnection",Connection)
    bridge=Bridge(store,Loopback(),DIR)
    with pytest.raises((ValueError,http.client.IncompleteRead)):
        bridge.send(item,pages,approved=True,marks=proof(pages))
    pending=store.records()[0]
    assert pending["phase"]=="uncertain" and pending["receipt"]==digest
    assert calls==["review"]
    bridge.reconnect()
    assert store.records()[0]["phase"]=="returned"
    assert calls==["review","status"]


@PG
@pytest.mark.parametrize("committed",[False,True])
def test_restart_revoked_worker_and_grant_hold_exact_draft_without_replay(tmp_path,committed):
    """Fixed fixture identity rotation only; no production pairing exists."""
    async def case():
        async with fixture_lab() as (pool,lab,supplier,batch), TestClient(TestServer(app_for(lab))) as c:
            await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
            upload=dict(batch=batch,revision=7,restaurant="a",supplier=supplier,
                        request_id=str(uuid4()),pages=[base64.b64encode(x).decode() for x in fixture(THREE)])
            async with c.post(API+"bundle",json=upload,headers=headers()) as response:
                assert response.status==200
                document=(await response.json())["data"]["document_id"]

            calls=[]
            class Wire(Loopback):
                drop=True
                def request(self,op,data):
                    calls.append(op)
                    if op=="review" and self.drop:
                        self.drop=False
                        if committed:
                            super().request(op,data)
                        raise ConnectionResetError
                    return super().request(op,data)

            wire=Wire(c.server.port)
            protect=Tokens()
            def restart():
                return Bridge(Store(tmp_path,protect),wire,DIR)
            bridge=restart()
            item=await asyncio.to_thread(bridge.receive)
            pages=transcript(THREE)
            with pytest.raises(ConnectionResetError):
                await asyncio.to_thread(bridge.send,item,pages,approved=True,marks=proof(pages))
            # Persisted, exact local draft and ambiguous receipt survive restart.
            expected,=bridge.store.records()
            assert expected["phase"]=="uncertain" and expected["pages"]==pages
            assert calls==["take","received","review"]
            old_token=lab.repo.worker_token
            lab.repo.worker_token="x"*43
            try:
                bridge=restart()
                with pytest.raises(RemoteError) as error:
                    await asyncio.to_thread(bridge.reconnect)
                assert error.value.status==401
                assert bridge.store.records()==[expected]
            finally:
                # Restoration applies only to the same disposable fixture.
                lab.repo.worker_token=old_token
            await pool.execute("UPDATE procurement_invoice_grants SET enabled=false WHERE user_id=3")
            bridge=restart()
            totals=await asyncio.to_thread(bridge.reconnect)
            assert totals["changed"]==1 and bridge.store.records()==[expected]
            assert calls==["take","received","review","status","status"]
            await pool.execute("UPDATE procurement_invoice_grants SET enabled=true WHERE user_id=3")
            bridge=restart()
            totals=await asyncio.to_thread(bridge.reconnect)
            after,=bridge.store.records()
            assert after["pages"]==pages and calls==["take","received","review","status","status","status"]
            if committed:
                assert totals["returned"]==1 and after["phase"]=="returned" and after["receipt"]==expected["receipt"]
            else:
                assert totals["review"]==1 and after["phase"]=="review" and after["receipt"] is None
            # Repeated reconnect must not replay review, even if server says
            # no prior receipt. A new review requires fresh human approval.
            await asyncio.to_thread(bridge.reconnect)
            assert calls.count("review")==1
            row=await pool.fetchrow("SELECT attempts,review IS NOT NULL AS reviewed FROM procurement_invoice_jobs WHERE document_id=$1",UUID(document))
            assert row["attempts"]==1 and row["reviewed"] is committed
    asyncio.run(case())


@PG
@pytest.mark.parametrize("committed",[False,True])
def test_manual_three_page_restart_does_not_change_order_or_replay(tmp_path,committed):
    """Manual multi-page upload: real loopback portal, PG and local queue."""
    async def case():
        async with fixture_lab() as (pool,lab,supplier,batch), TestClient(TestServer(app_for(lab))) as c:
            await pool.execute("UPDATE procurement_invoice_policy SET enabled=true,retention_approved_at=now()")
            async def post(op,body):
                async with c.post(API+op,json=body,headers=headers()) as response:
                    assert response.status==200,(response.status,await response.text())
                    return (await response.json())["data"]
            upload=dict(restaurant="a",supplier=supplier,request_id=str(uuid4()),
                        pages=[base64.b64encode(x).decode() for x in fixture(THREE)])
            initial=await post("list",{"restaurant":"a"})
            created=await post("bundle",upload)
            assert created["created"] is True
            same=await post("bundle",upload)
            assert same["document_id"]==created["document_id"] and same["created"] is False
            calls=[]
            class Wire(Loopback):
                drop_received=True
                drop_review=True
                def request(self,op,data):
                    calls.append(op)
                    if op=="received" and self.drop_received:
                        self.drop_received=False
                        super().request(op,data)
                        raise ConnectionResetError
                    if op=="review" and self.drop_review:
                        self.drop_review=False
                        if committed:
                            super().request(op,data)
                        raise ConnectionResetError
                    return super().request(op,data)
            wire=Wire(c.server.port)
            protect=Tokens()
            def restart():
                return Bridge(Store(tmp_path,protect),wire,DIR)
            bridge=restart()
            with pytest.raises(ConnectionResetError):
                await asyncio.to_thread(bridge.receive)
            bridge=restart()
            stored,=bridge.store.records()
            assert stored["phase"]=="stored" and not stored["job"]["linked"]
            assert stored["job"]["job_id"]==created["document_id"]
            assert len(stored["pages"])==3
            item=await asyncio.to_thread(bridge.reconcile,stored)
            assert item["phase"]=="review" and not item["job"]["linked"]
            pages=transcript(THREE)
            with pytest.raises(ConnectionResetError):
                await asyncio.to_thread(bridge.send,item,pages,approved=True,marks=proof(pages))
            bridge=restart()
            pending,=bridge.store.records()
            assert pending["phase"]=="uncertain" and pending["pages"]==pages
            assert calls==["take","received","received","review"]
            await asyncio.to_thread(bridge.reconnect)
            current,=bridge.store.records()
            assert calls==["take","received","received","review","status"]
            if committed:
                assert current["phase"]=="returned" and current["receipt"]==pending["receipt"]
            else:
                assert current["phase"]=="review" and current["receipt"] is None
            await asyncio.to_thread(bridge.reconnect)
            assert calls.count("review")==1
            catalog=await post("list",{"restaurant":"a"})
            assert catalog["posted"] is False and catalog["orders"]==initial["orders"]
            doc,=[d for d in catalog["documents"] if d["id"]==created["document_id"]]
            assert doc["batch"] is None
            if committed:
                assert doc["review"]["comparison"]=="unlinked"
                assert doc["review"]["accounting"]=="off"
                assert doc["review"]["total"]=="192.19"
                assert "receipt" not in doc["review"]
            else:
                assert doc["review"] is None
            row=await pool.fetchrow("SELECT attempts,review IS NOT NULL AS reviewed FROM procurement_invoice_jobs WHERE document_id=$1",UUID(created["document_id"]))
            assert row["attempts"]==1 and row["reviewed"] is committed
            assert await pool.fetchval("SELECT count(*) FROM procurement_invoice_jobs")==1
    asyncio.run(case())
