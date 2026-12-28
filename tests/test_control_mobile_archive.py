"""Synthetic mobile archive contracts and real migrated PostgreSQL requests."""
import asyncio
import hashlib
from io import BytesIO
from PIL import Image, PngImagePlugin
import json
import os
import subprocess
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, AsyncMock

import asyncpg
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from routes import control, control_mobile_archive as archive, portal_control_mobile as portal


def account(position, *, admin=False, superadmin=False, kind="mobile", **kwargs):
    return {"user_id": 1, "position": position, "is_admin": admin, "is_super_admin": superadmin,
            "control_client_kind": kind, "permissions": {"control_access": True}, **kwargs}


@pytest.mark.parametrize("position,admin,owner,expect", [
    ("Территориальный управляющий",True,False,("network","none")),
    ("Аудитор",True,False,("network","none")), ("Тайный гость",False,False,("network","none")),
    ("HR",True,False,("network","all")), ("Руководитель проекта",True,False,("network","all")),
    ("Администратор",True,True,("network","all")), ("Администратор",True,False,("own","ordinary")),
    ("УС",True,False,None), ("Сотрудник",True,False,None)])
def test_policy(position, admin, owner, expect):
    user=account(position,admin=admin,superadmin=owner)
    assert archive.policy(user)==expect
    assert archive.policy(dict(user,control_client_kind="desktop")) is None
    assert archive.policy(dict(user,is_fired=True)) is None


def pdf_inspection(binary, path):
    assert binary.startswith(b"%PDF-") and b"%%EOF" in binary[-100:]
    path.write_bytes(binary)
    txt=subprocess.check_output(["pdftotext",str(path),"-"],text=True)
    metadata=subprocess.check_output(["pdfinfo",str(path)],text=True)
    assert "WOKKER CONTROL" in metadata and "SecretMarker" not in metadata
    assert "SecretMarker" not in txt
    assert "https://" not in txt and b"/Annots" not in binary and b"/EmbeddedFiles" not in binary
    assert b"/Subtype /Image" not in binary
    return txt


def test_pdf_projection(tmp_path):
    r={"restaurant_name":"Учебная точка","kind":"guest","completed_at":"2026-12-28T15:00:00+00:00",
       "score":85,"sections":[{"number":1,"score":70,"passed":1,"failed":1}]}
    text=pdf_inspection(archive.render_pdf(r),tmp_path/"archive.pdf")
    assert "Скрыто" in text and "Гостевой визит" in text
    assert "Раздел 1" in text
    assert "Демо-аудитор" in pdf_inspection(archive.render_pdf(dict(r,author="Демо-аудитор")),tmp_path/"name.pdf")


def test_invalid_filters():
    for body in [{"kind":"any"},{"offset":True},{"offset":10001},{"from":"2026-02-31"},
                 {"from":"2026-12-28","to":"2026-12-27"},{"user":1},{"territory":"\x00"}]:
        with pytest.raises(ValueError): archive.validated_list(body)


def test_archive_requests_postgres(tmp_path):
    dsn=os.getenv("CONTROL_TEST_DSN")
    if not dsn: pytest.skip("CONTROL_TEST_DSN is not configured")

    async def run():
        conn=await asyncpg.connect(dsn)
        tx=conn.transaction(isolation="repeatable_read")
        await tx.start()
        class Single:
            @asynccontextmanager
            async def acquire(self): yield conn
        roles=[
          ("tu","Территориальный управляющий",True,False),
          ("aud","Аудитор",False,False),("guest","Тайный гость",False,False),
          ("hr","HR",True,False),("project","Руководитель проекта",True,False),
          ("owner","Администратор",True,True),("admin","Администратор",True,False),
          ("local","Администратор",True,False),("other","УС",False,False),
          ("former","Сотрудник",False,False),("desktop","Администратор",True,True)]
        tokens={};users={}
        try:
            await conn.execute("INSERT INTO restaurants(key,name,force_status) VALUES('archive-a','Archive Test A','open'),('archive-b','Archive Test B','open'),('archive-closed','Archive Closed','temporary_closed'),('archive-office','Офис','open')")
            for i,(name,position,admin,owner) in enumerate(roles):
                uid=989100+i;users[name]=uid;token=f"{i:064x}";tokens[name]=token
                perms={"control_access": True}
                if name=="admin":perms["control_view_all"]=True
                await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,is_super_admin,permissions)
                    VALUES($1,$2,$3,$4,'archive-a',$5,$6,$7::jsonb)""",
                    uid,"Author-"+name,"archive-"+name,position,admin,owner,json.dumps(perms))
                await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,$3)",
                   hashlib.sha256(token.encode()).hexdigest(),uid,"desktop" if name=="desktop" else "mobile")
            await conn.execute("UPDATE restaurants SET territory_manager_id=CASE WHEN key IN ('archive-a','archive-office') THEN $1::bigint ELSE $2::bigint END WHERE key LIKE 'archive-%'",users["tu"],users["owner"])
            await conn.execute("INSERT INTO control_guest_identity_history(user_id,full_name,login) VALUES($1,'Author-former','archive-former')",users["former"])
            template=await conn.fetchval("INSERT INTO control_templates(title,created_by) VALUES('Archive Test', $1) RETURNING id",users["owner"])
            defs={}
            for i,category in enumerate(("audit","mystery_guest","unknown"),1):
                definition={"title":"SecretMarker https://example.invalid/","category":category,"sections":[{"title":"SecretMarker","questions":[{"text":"SecretMarker","type":"yes_no_na","weight":1,"required":True}]}]}
                defs[category]=await conn.fetchval("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,$2,$3::jsonb) RETURNING id",template,i,json.dumps(definition))
            at=datetime(2090,1,1,22,10,tzinfo=timezone.utc)
            async def add(rest,category,who,delta,*,state="active",complete=True,guest=False):
                when=at+timedelta(minutes=delta)
                return await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_at,completed_by,score,answers,report_state,guest_id)
                   VALUES($1,$2,$3,$4,$5,$6,94,$7::jsonb,$8,$9) RETURNING id""",
                   rest,defs[category],users["owner"],when,when if complete else None,users[who] if complete else None,
                   '{"0:0":{"value":"yes","comment":"SecretMarker Author-guest"}}',state,users["guest"] if guest else None)
            ids={}
            ids["op"]=await add("archive-a","audit","aud",0)
            ids["guest"]=await add("archive-b","mystery_guest","guest",1,guest=True)
            ids["historic"]=await add("archive-b","audit","former",2)
            ids["draft"]=await add("archive-b","audit","aud",3,complete=False)
            ids["trash"]=await add("archive-a","audit","aud",4,state="trash")
            ids["closed"]=await add("archive-closed","audit","aud",5)
            ids["office"]=await add("archive-office","audit","aud",6)
            ids["unknown"]=await add("archive-a","unknown","aud",7)
            image=BytesIO();meta=PngImagePlugin.PngInfo();meta.add_text("author","SecretMarker Author-guest")
            Image.new("RGB",(24,24),"red").save(image,format="PNG",pnginfo=meta)
            await conn.execute("INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content) VALUES($1,'0:0',$2,'image/png',$3)",ids["guest"],users["guest"],image.getvalue())
            app=web.Application();app.add_routes(control.routes)
            async with TestClient(TestServer(app)) as client:
                async def post(who,op,body,status=200,**kwargs):
                    headers=kwargs.pop("headers",{"Authorization":"Bearer "+tokens[who]})
                    async with client.post(archive.BASE+op,json=body,headers=headers,**kwargs) as result:
                        assert result.status==status,(who,op,result.status,await result.text())
                        return await result.json()
                async def download(who,cid,status=200,*,hint=None,headers=None,kind="mobile"):
                    tok=tokens[who]
                    hdr={"Cookie":"wokker_control_resume_mobile="+tok} if headers is None else headers
                    async with client.post(archive.BASE+"download",data={"id":str(cid),"kind":kind,
                        "session_hint":hint or tok[-16:]},headers=hdr) as response:
                        assert response.status==status,(who,response.status,await response.text())
                        if status==200:
                            assert response.headers["Content-Type"]=="application/pdf"
                            assert response.headers["Content-Disposition"]==f'attachment; filename="WOKKER-Control-{cid}.pdf"'
                            assert response.headers["Cache-Control"]=="no-store"
                            return await response.read()
                with patch.object(control.db,"get_pool",return_value=Single()):
                    for who in ("tu","aud","guest","hr","project","owner","admin","local"):
                        items=await post(who,"list",{"from":"2090-01-02","to":"2090-01-02"})
                        visible={int(x["id"]) for x in items["items"]}
                        expected={ids["op"]} if who=="local" else {ids["op"],ids["guest"],ids["historic"]}
                        assert visible==expected,(who,visible,expected)
                        assert all("author" not in x for x in items["items"])
                        for target in ("guest","op","historic"):
                            cid=ids[target]
                            if who=="local" and target!="op":
                                await post(who,"detail",{"id":cid},404);await download(who,cid,404);continue
                            detail=(await post(who,"detail",{"id":cid}))["report"]
                            disclose=who in ("hr","project","owner") or who in ("admin","local") and target=="op"
                            assert ("author" in detail)==disclose
                            assert "SecretMarker" not in json.dumps(detail) and "photo_id" not in json.dumps(detail)
                            name={"guest":"Author-guest","op":"Author-aud","historic":"Author-former"}[target]
                            binary=await download(who,cid)
                            plain=pdf_inspection(binary,tmp_path/f"{who}-{target}.pdf")
                            assert (name in plain)==disclose
                        for hidden in ("draft","trash","closed","office","unknown"):
                            await post(who,"detail",{"id":ids[hidden]},404)
                            await download(who,ids[hidden],404)
                    for who in ("aud","guest"):
                        async with client.post("/api/control/checks/draft",json={"id":ids["draft"]},
                                               headers={"Authorization":"Bearer "+tokens[who]}) as response:
                            assert response.status==404
                    result=await post("tu","list",{"kind":"guest","restaurant":"archive-b","from":"2090-01-02","to":"2090-01-02"})
                    assert {int(x["id"]) for x in result["items"]}=={ids["guest"]}
                    region=next(x["territory"] for x in result["restaurants"] if x["key"]=="archive-b")
                    result=await post("tu","list",{"territory":region,"from":"2090-01-02","to":"2090-01-02"})
                    assert {int(x["id"]) for x in result["items"]}=={ids["guest"],ids["historic"]}
                    for who in ("other","desktop"):
                        await post(who,"list",{},403);await post(who,"detail",{"id":ids["op"]},403);await download(who,ids["op"],403)
                    await post("tu","detail",{"id":ids["op"]},403,headers={})
                    await download("tu",ids["op"],403,hint="wrong")
                    await download("tu",ids["op"],403,headers={"Cookie":"wokker_control_resume_mobile="+tokens["tu"],"Sec-Fetch-Site":"cross-site"})
                    # Portal grant exact session hint, cryptographic account binding, mobile only.
                    secret=b"synthetic-test-secret";dbkey="archive-test-key"
                    record=dict(await conn.fetchrow("SELECT * FROM users WHERE user_id=$1",users["tu"]))
                    nonce,grant=portal._issue(secret,dbkey,users["tu"],"territory")
                    headers={"Cookie":portal.COOKIE+"="+grant}
                    with patch("routes.portal_pilot.primary_enabled",return_value=True),patch.object(portal,"is_portal_same_origin",return_value=True),patch.object(portal,"is_mobile_portal_session",return_value=True),patch.object(portal,"get_portal_session_user",new=AsyncMock(return_value=record)),patch.object(portal,"_portal_secret",return_value=secret),patch.object(portal,"_request_db_key",return_value=dbkey):
                        result=await post("tu","detail",{"id":ids["guest"]},headers={**headers,"X-Wokker-Portal":"control-mobile",portal.CONTEXT_HEADER:nonce})
                        assert "author" not in result["report"]
                        await download("tu",ids["guest"],headers=headers,kind="control-mobile",hint=nonce)
                        await download("tu",ids["guest"],403,headers=headers,kind="control-mobile",hint="0"*32)
        finally:
            await tx.rollback();await conn.close()
    asyncio.run(run())
