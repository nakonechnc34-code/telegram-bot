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


def item_fixture(category="audit"):
    # Deliberately hostile text/labels and arbitrary numbers. Only enums and
    # directional numeric results are allowed in the archive.
    kinds=["yes_no_na","yes_no_na","yes_no_na","number","temperature","number","text","photo"]
    questions=[]
    for i,k in enumerate(kinds):
        q={"text":"SecretMarker https://example.invalid/","type":k,"weight":0 if k in ("text","photo") else 1}
        if k in ("temperature","number"):
            q.update(lower=-10 if k=="temperature" else 0, upper=10 if k=="temperature" else 100)
        questions.append(q)
    answers={f"0:{i}":{"value":v,"comment":"SecretMarker Author-guest"} for i,v in enumerate(
        ["yes","no","na","654321","-44.1234","12.3456","SecretMarker https://example.invalid/", "photo"])}
    definition={"title":"SecretMarker https://example.invalid/","category":category,
                "sections":[{"title":"SecretMarker Author-guest","questions":questions}]}
    return definition, answers


def test_structured_items_and_pdf_do_not_expose_raw_values(tmp_path):
    definition,answers=item_fixture("mystery_guest")
    sections=archive.project_sections(definition,answers,["0:7"])
    items=sections[0]["items"]
    assert items == [
        {"number":1,"kind":"yes_no_na","status":"passed","answer":"yes"},
        {"number":2,"kind":"yes_no_na","status":"failed","answer":"no"},
        {"number":3,"kind":"yes_no_na","status":"excluded","answer":"na"},
        {"number":4,"kind":"number","status":"failed","numeric_result":"above"},
        {"number":5,"kind":"temperature","status":"failed","numeric_result":"below"},
        {"number":6,"kind":"number","status":"passed","numeric_result":"within"},
        {"number":7,"kind":"text","status":"evidence"},
        {"number":8,"kind":"photo","status":"evidence"}
    ]
    encoded=json.dumps(sections)
    report={"restaurant_name":"Учебная точка","kind":"guest","completed_at":"2026-12-28T15:00:00+00:00",
            "score":85,"sections":sections}
    text=pdf_inspection(archive.render_pdf(report),tmp_path/"items.pdf")
    for marker in ("SecretMarker","Author-guest","654321","44.1234","12.3456","https://"):
        assert marker not in encoded and marker not in text
    for label in ("Пункт 1.1","Пункт 1.8","Выше нормы","Ниже нормы","В пределах нормы","Пропуск",
                  "Текст скрыт","Фото не включено","Нарушение"):
        assert label in text


def test_malformed_items_fail_closed():
    assert archive.item_projection({"type":"SecretMarker","status":"SecretMarker","value":"SecretMarker"},1)=={
        "number":1,"kind":"unknown","status":"unknown"}
    assert archive.item_projection({"type":"yes_no_na","status":"passed","value":"no"},1)=={"number":1,"kind":"yes_no_na","status":"unknown"}
    assert archive.item_projection({"type":"number","status":"passed","value":"654321","lower":0,"upper":1},1)=={"number":1,"kind":"number","status":"unknown"}
    assert "numeric_result" not in archive.item_projection({"type":"number","status":"failed","value":"SecretMarker","lower":0,"upper":1},1)
    definition,answers=item_fixture()
    with pytest.raises(ValueError): archive.project_sections(None,answers,[])
    with pytest.raises(ValueError): archive.project_sections(definition,[],[])
    with pytest.raises(ValueError): archive.project_sections({"sections":[{"title":"SecretMarker","questions":[{}]*501}]},{},[])
    answers["0:0"]["value"]="SecretMarker"
    sections=archive.project_sections(definition,answers,["0:7"])
    assert sections[0]["items"][0]=={"number":1,"kind":"yes_no_na","status":"unknown"}
    assert "SecretMarker" not in json.dumps(sections)


def test_pdf_uses_all_500_items_without_embedded_material(tmp_path):
    definition={"title":"SecretMarker","sections":[{"title":"SecretMarker","questions":[
        {"text":"SecretMarker","type":"yes_no_na","weight":1} for _ in range(500)]}]}
    answers={f"0:{i}":"yes" for i in range(500)}
    sections=archive.project_sections(definition,answers,[])
    report={"restaurant_name":"Учебная точка","kind":"op","completed_at":"2026-12-28T15:00:00+00:00",
            "score":100,"sections":sections}
    text=pdf_inspection(archive.render_pdf(report),tmp_path/"large.pdf")
    assert "Пункт 1.1" in text and "Пункт 1.500" in text
    import re
    assert len(set(re.findall(r"Пункт 1\.(\d+)",text)))==500


def test_source_check_short_circuits_restricted_roles_and_unpublished_evidence():
    from types import SimpleNamespace
    conn=SimpleNamespace(fetchrow=AsyncMock())
    assert asyncio.run(archive.existing_source_pdf_allowed(conn,account("ТУ"),("network","none"),1)) is False
    conn.fetchrow.assert_not_awaited()
    conn.fetchrow=AsyncMock(return_value={"guest":True,"evidence_public":False})
    assert asyncio.run(archive.existing_source_pdf_allowed(conn,account("HR",admin=True),("network","all"),1)) is False
    conn.fetchrow.assert_awaited_once()
    conn.fetchrow=AsyncMock(side_effect=[{"guest":True,"evidence_public":True},{"photos":201,"bytes":100}])
    assert asyncio.run(archive.existing_source_pdf_allowed(conn,account("HR",admin=True),("network","all"),1)) is False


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
                definition,answers=item_fixture(category)
                defs[category]=await conn.fetchval("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,$2,$3::jsonb) RETURNING id",template,i,json.dumps(definition))
            at=datetime(2090,1,1,22,10,tzinfo=timezone.utc)
            async def add(rest,category,who,delta,*,state="active",complete=True,guest=False):
                when=at+timedelta(minutes=delta)
                return await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_at,completed_by,score,answers,report_state,guest_id)
                   VALUES($1,$2,$3,$4,$5,$6,94,$7::jsonb,$8,$9) RETURNING id""",
                   rest,defs[category],users["owner"],when,when if complete else None,users[who] if complete else None,
                   json.dumps(answers),state,users["guest"] if guest else None)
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
            await conn.execute("INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content) VALUES($1,'0:7',$2,'image/png',$3)",ids["guest"],users["guest"],image.getvalue())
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
                            assert detail["items_available"] is True
                            assert detail["source_pdf_available"] == (who in ("hr","project","owner"))
                            assert len(detail["sections"][0]["items"])==8
                            assert detail["sections"][0]["items"][3]["numeric_result"]=="above"
                            assert detail["sections"][0]["items"][4]["numeric_result"]=="below"
                            assert detail["sections"][0]["items"][5]["numeric_result"]=="within"
                            encoded=json.dumps(detail)
                            for marker in ("SecretMarker","photo_id","654321","44.1234","12.3456","https://"):
                                assert marker not in encoded
                            name={"guest":"Author-guest","op":"Author-aud","historic":"Author-former"}[target]
                            binary=await download(who,cid)
                            plain=pdf_inspection(binary,tmp_path/f"{who}-{target}.pdf")
                            assert (name in plain)==disclose
                            assert "Пункт 1.8" in plain and "Выше нормы" in plain
                            assert all(x not in plain for x in ("654321","44.1234","12.3456"))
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
                    async def source_pdf(who,cid,status=200,*,hint=None,headers=None,kind="mobile"):
                        tok=tokens[who]
                        hdr={"Cookie":"wokker_control_resume_mobile="+tok} if headers is None else headers
                        async with client.post("/api/control/checks/operational/download",
                                data={"id":str(cid),"kind":kind,"session_hint":hint or tok[-16:]},headers=hdr) as response:
                            assert response.status==status,(who,cid,response.status,await response.text())
                            if status==200:
                                assert response.content_type=="application/pdf"
                                assert "attachment" in response.headers["Content-Disposition"]
                                binary=await response.read()
                                assert binary.startswith(b"%PDF-")
                                sample=tmp_path/f"original-{who}-{cid}.pdf";sample.write_bytes(binary)
                                assert "SecretMarker" in subprocess.check_output(["pdftotext",str(sample),"-"],text=True)
                    for who in ("hr","project","owner"):
                        for target in ("guest","op"):
                            await source_pdf(who,ids[target])
                    # Oversize original evidence is still omitted from the safe
                    # archive and the original button is not offered.
                    oversize=await add("archive-b","audit","aud",18)
                    await conn.execute("""INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content,gallery_slot)
                        SELECT $1,'0:7',$2,'image/png',$3,g FROM generate_series(0,200) g""",
                        oversize,users["aud"],image.getvalue())
                    result=(await post("owner","detail",{"id":oversize}))["report"]
                    assert result["source_pdf_available"] is False and result["items_available"] is True
                    await source_pdf("owner",oversize,413)
                    # Invalid historic template remains score-only and has no
                    # original button, avoiding an unsafe or broken render.
                    bad_version=await conn.fetchval("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,9,'{\"category\":\"audit\",\"title\":\"SecretMarker\"}'::jsonb) RETURNING id",template)
                    bad=await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_at,completed_by,score,answers)
                         VALUES('archive-a',$1,$2,$3,$3,$2,94,'{}') RETURNING id""",bad_version,users["owner"],at+timedelta(days=3))
                    result=(await post("owner","detail",{"id":bad}))["report"]
                    assert result["sections"]==[] and not result["items_available"] and not result["source_pdf_available"]
                    assert "Детальные пункты недоступны" in pdf_inspection(await download("owner",bad),tmp_path/"fallback.pdf")
                    own_ids={who:await add("archive-a","audit",who,20+i) for i,who in enumerate(("hr","project"))}
                    for who in ("hr","project","owner"):
                        role_kind="owner" if who=="owner" else "network"
                        portal_user=dict(await conn.fetchrow("SELECT * FROM users WHERE user_id=$1",users[who]))
                        p_secret=b"synthetic-test-secret";p_key="archive-test-key"
                        nonce_priv,grant_priv=portal._issue(p_secret,p_key,users[who],role_kind)
                        cookie={"Cookie":portal.COOKIE+"="+grant_priv}
                        proof={**cookie,"X-Wokker-Portal":"control-mobile",portal.CONTEXT_HEADER:nonce_priv}
                        with patch("routes.portal_pilot.primary_enabled",return_value=True),patch.object(portal,"is_portal_same_origin",return_value=True),patch.object(portal,"is_mobile_portal_session",return_value=True),patch.object(portal,"get_portal_session_user",new=AsyncMock(return_value=portal_user)),patch.object(portal,"_portal_secret",return_value=p_secret),patch.object(portal,"_request_db_key",return_value=p_key):
                            for target in (ids["op"],ids["guest"]):
                                result=(await post(who,"detail",{"id":target},headers=proof))["report"]
                                allowed=who=="owner"
                                assert result["source_pdf_available"] is allowed
                                await source_pdf(who,target,status=200 if allowed else 404,headers=cookie,kind="control-mobile",hint=nonce_priv)
                            if who in own_ids:
                                result=(await post(who,"detail",{"id":own_ids[who]},headers=proof))["report"]
                                assert result["source_pdf_available"] is True
                                await source_pdf(who,own_ids[who],headers=cookie,kind="control-mobile",hint=nonce_priv)
                    # Portal grant exact session hint, cryptographic account binding, mobile only.
                    secret=b"synthetic-test-secret";dbkey="archive-test-key"
                    record=dict(await conn.fetchrow("SELECT * FROM users WHERE user_id=$1",users["tu"]))
                    nonce,grant=portal._issue(secret,dbkey,users["tu"],"territory")
                    headers={"Cookie":portal.COOKIE+"="+grant}
                    with patch("routes.portal_pilot.primary_enabled",return_value=True),patch.object(portal,"is_portal_same_origin",return_value=True),patch.object(portal,"is_mobile_portal_session",return_value=True),patch.object(portal,"get_portal_session_user",new=AsyncMock(return_value=record)),patch.object(portal,"_portal_secret",return_value=secret),patch.object(portal,"_request_db_key",return_value=dbkey):
                        result=await post("tu","detail",{"id":ids["guest"]},headers={**headers,"X-Wokker-Portal":"control-mobile",portal.CONTEXT_HEADER:nonce})
                        assert "author" not in result["report"] and not result["report"]["source_pdf_available"]
                        await download("tu",ids["guest"],headers=headers,kind="control-mobile",hint=nonce)
                        await download("tu",ids["guest"],403,headers=headers,kind="control-mobile",hint="0"*32)
                    await conn.execute("UPDATE users SET is_fired=TRUE WHERE user_id=$1",users["hr"])
                    await post("hr","detail",{"id":ids["op"]},403)
        finally:
            await tx.rollback();await conn.close()
    asyncio.run(run())
