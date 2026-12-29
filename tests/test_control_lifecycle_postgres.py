"""End-to-end route integration on the disposable migrated CI database."""
import asyncio
import base64
import hashlib
import io
import json
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import asyncpg
import pytest
from PIL import Image
from routes import control


def test_audit_correction_lifecycle():
    dsn = os.getenv("CONTROL_TEST_DSN")
    if not dsn:
        pytest.skip("CONTROL_TEST_DSN is not configured")

    async def run():
        conn = await asyncpg.connect(dsn)
        tx = conn.transaction()
        await tx.start()
        class SingleConnection:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        async def call(handler, kind, token, body, expected=200):
            req = SimpleNamespace(app={}, path="/api/control/" + kind,
                                  headers={"Authorization": "Bearer " + token},
                                  json=AsyncMock(return_value=body))
            result = await handler(req)
            assert result.status == expected, (kind, result.status, result.body)
            return json.loads(result.text) if result.content_type == "application/json" else result

        tokens = {name: char * 64 for name, char in
                  (("admin", "a"), ("mobile", "b"), ("worker", "c"), ("foreign", "d"), ("guest", "e"))}
        try:
            await conn.execute("INSERT INTO restaurants(key,name) VALUES ('lifecycle-a','CI A'),('lifecycle-b','CI B')")
            await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_super_admin,permissions)
                VALUES (981001,'CI admin','lifecycle-admin','Администратор','lifecycle-a',TRUE,'{}'),
                (981002,'CI worker','lifecycle-worker','УС','lifecycle-a',FALSE,'{"control_access":true}'),
                (981003,'CI foreign','lifecycle-foreign','УС','lifecycle-b',FALSE,'{"control_access":true}'),
                (981004,'CI guest','lifecycle-guest','Тайный гость','lifecycle-a',FALSE,'{"control_access":true}')""")
            for name, uid, kind in [("admin",981001,"desktop"),("mobile",981001,"mobile"),
                                     ("worker",981002,"mobile"),("foreign",981003,"mobile"),("guest",981004,"mobile")]:
                await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,$3)",
                                   hashlib.sha256(tokens[name].encode()).hexdigest(),uid,kind)
            image = io.BytesIO()
            Image.new("RGB",(640,320),"white").save(image,format="PNG")
            photo = base64.b64encode(image.getvalue()).decode()
            definition = {"title":"CI аудит","category":"audit","sections":[{"title":"Кухня","questions":[
                {"text":"Температура","type":"temperature","weight":5,"lower":0,"upper":5,
                 "critical":True,"required":True,"photo_required":True,"comment_required":True}]}]}
            with patch.object(control.db,"get_pool",return_value=SingleConnection()):
                t = await call(control.save_template,"templates/save",tokens["admin"],definition)
                await call(control.save_template,"templates/save",tokens["mobile"],definition,403)
                a = await call(control.assign_check,"checks/assign",tokens["mobile"],
                    {"restaurant_key":"lifecycle-a","template_id":t["id"],"version":t["version"],"due_at":"2090-01-01T12:00:00+03:00"},201)
                cid = a["id"]
                await conn.execute("UPDATE restaurants SET force_status=\'closed\' WHERE key=\'lifecycle-a\'")
                closed_catalog = await call(control.restaurants,"restaurants",tokens["admin"],{})
                assert "lifecycle-a" not in {r["key"] for r in closed_catalog["restaurants"]}
                closed_checks = await call(control.list_checks,"checks",tokens["worker"],{})
                assert cid not in {r["id"] for r in closed_checks["checks"]}
                await call(control.check_draft,"checks/draft",tokens["worker"],{"id":cid},404)
                await conn.execute("UPDATE restaurants SET force_status=\'open\' WHERE key=\'lifecycle-a\'")
                await call(control.check_draft,"checks/draft",tokens["foreign"],{"id":cid},404)
                await call(control.check_draft,"checks/draft",tokens["guest"],{"id":cid},404)
                await call(control.check_draft,"checks/draft",tokens["admin"],{"id":cid},403)
                d = await call(control.check_draft,"checks/draft",tokens["worker"],{"id":cid})
                assert d["revision"] == 0
                answers = {"0:0":{"value":"7","comment":"Отклонение"}}
                payload = {"id":cid,"revision":0,"draft":{"answers":answers,"comments":{"0:0":"Отклонение"},"index":0}}
                saved = await call(control.check_draft,"checks/draft/save",tokens["worker"],payload)
                assert saved["revision"] == 1
                await call(control.check_draft,"checks/draft/save",tokens["mobile"],payload,409)
                restored = await call(control.check_draft,"checks/draft",tokens["worker"],{"id":cid})
                assert restored["draft"]["answers"] == answers
                other = await call(control.check_draft,"checks/draft",tokens["mobile"],{"id":cid})
                assert other["revision"] == 1 and other["draft"] is None
                await call(control.complete_check,"checks/complete",tokens["mobile"],{"id":cid,"revision":1,"answers":answers},409)
                await call(control.complete_check,"checks/complete",tokens["worker"],{"id":cid,"revision":1,"answers":answers},400)
                upload = {"id":cid,"revision":1,"question_key":"0:0","photo":photo,
                          "gallery_slot":0,"request_id":"a"*32}
                async def upload_binary(payload, token=tokens["worker"], status=200, raw=None):
                    raw = base64.b64decode(payload["photo"]) if raw is None else raw
                    headers = {"Authorization": "Bearer " + token,
                               "X-Control-Check-Id": str(payload["id"]),
                               "X-Control-Question-Key": payload["question_key"],
                               "X-Control-Gallery-Slot": str(payload["gallery_slot"]),
                               "X-Control-Revision": str(payload["revision"]),
                               "X-Control-Request-Id": payload["request_id"]}
                    req = SimpleNamespace(app={},path="/api/control/checks/photo",
                                          headers=headers,content_type="application/octet-stream",
                                          content_length=len(raw),read=AsyncMock(return_value=raw))
                    result=await control.upload_check_photo(req)
                    assert result.status==status,(result.status,result.body)
                    return json.loads(result.text)

                p = await upload_binary(upload)
                assert p["revision"] == 2
                assert await upload_binary(upload) == p
                await upload_binary(upload,tokens["foreign"],404)
                await upload_binary(upload,status=400,raw=b"invalid data")
                await upload_binary(upload,status=413,raw=b"x"*(5*1024*1024+1))
                assert await call(control.upload_check_photo,"checks/photo",tokens["worker"],upload) == p
                await call(control.upload_check_photo,"checks/photo",tokens["worker"],dict(upload,request_id="b"*32),409)
                await call(control.upload_check_photo,"checks/photo",tokens["worker"],dict(upload,revision=2,gallery_slot=-1),400)
                await call(control.upload_check_photo,"checks/photo",tokens["worker"],dict(upload,revision=2,gallery_slot=32768),400)
                revision = 2
                ids = [str(p["id"])]
                for slot in range(1,13):
                    added = await call(control.upload_check_photo,"checks/photo",tokens["worker"],
                        dict(upload,revision=revision,gallery_slot=slot,request_id=format(slot,"032x")))
                    revision += 1
                    assert added["revision"] == revision
                    ids.append(str(added["id"]))
                assert len(set(ids)) == 13
                restored = await call(control.check_draft,"checks/draft",tokens["worker"],{"id":cid})
                assert restored["photo_keys"] == ["0:0"]
                assert [item["id"] for item in restored["photos"]] == ids
                assert [item["gallery_slot"] for item in restored["photos"]] == list(range(13))
                assert all(item["can_delete"] is True for item in restored["photos"])
                foreign_owner = await call(control.check_draft,"checks/draft",tokens["mobile"],{"id":cid})
                assert all(item["can_delete"] is False for item in foreign_owner["photos"])
                preview = {"id":cid,"photo_id":ids[12]}
                original = await call(control.draft_check_photo,"checks/draft/photo",tokens["worker"],preview)
                assert original.content_type == "image/png"
                assert Image.open(io.BytesIO(original.body)).size == (640, 320)
                thumb_request = dict(preview, thumbnail=True)
                thumbnail = await call(control.draft_check_photo,"checks/draft/photo",tokens["worker"],thumb_request)
                assert Image.open(io.BytesIO(thumbnail.body)).size == (240, 120)
                assert "no-store" in thumbnail.headers["Cache-Control"]
                await call(control.draft_check_photo,"checks/draft/photo",tokens["worker"],dict(preview,thumbnail="true"),400)
                await call(control.draft_check_photo,"checks/draft/photo",tokens["foreign"],thumb_request,404)
                await call(control.draft_check_photo,"checks/draft/photo",tokens["foreign"],preview,404)
                await call(control.draft_check_photo,"checks/draft/photo",tokens["guest"],preview,404)
                await call(control.draft_check_photo,"checks/draft/photo",tokens["admin"],preview,403)
                other_image = io.BytesIO()
                Image.new("RGB",(16,16),"red").save(other_image,format="PNG")
                other_photo = base64.b64encode(other_image.getvalue()).decode()
                replaced = await call(control.upload_check_photo,"checks/photo",tokens["worker"],
                    dict(upload,revision=revision,gallery_slot=12,request_id="c"*32,photo=other_photo))
                revision += 1
                assert str(replaced["id"]) == ids[12] and replaced["revision"] == revision
                assert (await call(control.draft_check_photo,"checks/draft/photo",tokens["worker"],preview)).body != (await call(control.draft_check_photo,"checks/draft/photo",tokens["worker"],{"id":cid,"photo_id":ids[0]})).body
                removal = {"id":cid,"photo_id":ids[2],"revision":revision}
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["foreign"],removal,404)
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["guest"],removal,404)
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["admin"],removal,403)
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["mobile"],removal,404)
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["worker"],dict(removal,revision=revision-1),409)
                removed = await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["worker"],removal)
                revision += 1
                assert removed == {"revision":revision,"question_key":"0:0","remaining":12}
                await call(control.draft_check_photo,"checks/draft/photo",tokens["worker"],{"id":cid,"photo_id":ids[2]},404)
                added = await call(control.upload_check_photo,"checks/photo",tokens["worker"],
                    dict(upload,revision=revision,gallery_slot=2,request_id="d"*32))
                revision += 1
                assert str(added["id"]) != ids[2]
                ids[2] = str(added["id"])
                assert await conn.fetchval("SELECT count(*) FROM control_check_photos WHERE check_id=$1",cid) == 13
                await call(control.complete_check,"checks/complete",tokens["worker"],{"id":cid,"revision":revision-1,"answers":answers},409)
                result = await call(control.complete_check,"checks/complete",tokens["worker"],{"id":cid,"revision":revision,"answers":answers})
                assert result == {"score":0,"violations":1}
                await call(control.complete_check,"checks/complete",tokens["worker"],{"id":cid,"revision":revision,"answers":answers},409)
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["worker"],{"id":cid,"photo_id":ids[0],"revision":revision},409)
                await call(control.draft_check_photo,"checks/draft/photo",tokens["worker"],{"id":cid,"photo_id":ids[0]},404)
                await call(control.check_draft,"checks/draft/save",tokens["worker"],payload,409)
                await call(control.check_report,"checks/report",tokens["foreign"],{"id":cid},404)
                report = (await call(control.check_report,"checks/report",tokens["admin"],{"id":cid}))["report"]
                assert report["score"] == 0 and report["summary"]["failed"] == 1
                pid = report["sections"][0]["items"][0]["photo_id"]
                assert report["sections"][0]["items"][0]["photo_ids"] == ids
                assert pid == ids[0]
                await call(control.report_photo,"checks/report/photo",tokens["foreign"],{"id":cid,"photo_id":pid},404)
                image_result = await call(control.report_photo,"checks/report/photo",tokens["worker"],{"id":cid,"photo_id":pid})
                assert image_result.content_type == "image/png"
                tasks = await conn.fetch("SELECT id FROM control_tasks WHERE check_id=$1",cid)
                assert len(tasks) == 1
                tid = tasks[0]["id"]
                assign = {"id":tid,"action":"assign","assignee_id":"981002","due_at":"2090-01-02T12:00:00+03:00"}
                await call(control.change_task,"tasks/change",tokens["mobile"],assign,403)
                await call(control.change_task,"tasks/change",tokens["admin"],assign)
                await call(control.change_task,"tasks/change",tokens["worker"],{"id":tid,"action":"start"})
                await call(control.change_task,"tasks/change",tokens["worker"],{"id":tid,"action":"submit","comment":"Исправлено","photo":photo})
                await call(control.change_task,"tasks/change",tokens["worker"],{"id":tid,"action":"approve"},403)
                await call(control.change_task,"tasks/change",tokens["admin"],{"id":tid,"action":"return","comment":"Проверить ещё раз"})
                await call(control.change_task,"tasks/change",tokens["worker"],{"id":tid,"action":"submit","comment":"Повторно исправлено","photo":photo})
                await call(control.change_task,"tasks/change",tokens["admin"],{"id":tid,"action":"approve"})
                visible_tasks=await call(control.list_tasks,"tasks",tokens["worker"],{})
                assert any(t["id"]==tid and t["restaurant_name"]=="CI A" for t in visible_tasks["tasks"])
                ev = await call(control.task_evidence,"tasks/evidence",tokens["worker"],{"id":tid})
                assert ev["before"] and len(ev["after"]) == 2 and ev["history"][0]["action"] == "approve"
                assert [item["id"] for item in ev["before_photos"]] == ids
                await call(control.task_evidence,"tasks/evidence",tokens["foreign"],{"id":tid},404)
                await call(control.task_evidence,"tasks/evidence",tokens["guest"],{"id":tid},403)
                assert await conn.fetchval("SELECT status FROM control_tasks WHERE id=$1",tid) == "closed"
                assert await conn.fetchval("SELECT draft_payload IS NULL FROM control_checks WHERE id=$1",cid)
                assert await conn.fetchval("SELECT count(*) FROM control_check_drafts WHERE check_id=$1",cid)==0
                # CONTROL 5.2: preserve originals, recalculate and enforce desktop HR/superadmin.
                completed_at=await conn.fetchval("SELECT completed_at FROM control_checks WHERE id=$1",cid)
                await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,permissions)
                    VALUES(981005,'CI HR','lifecycle-hr','HR','lifecycle-b',TRUE,'{"control_access":true}')""")
                hr_token="f"*64
                await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,981005,'desktop')",
                    hashlib.sha256(hr_token.encode()).hexdigest())
                get_path="reports/manage/get"
                change_path="reports/manage/change"
                version_path="reports/manage/version"
                photo_path="reports/manage/photo"
                manage={"id":cid,"revision":0,"action":"edit","reason":"Исправление ошибки аудитора",
                        "answers":{"0:0":{"value":"3","comment":"Уточнено"}},
                        "photo_change":{"action":"replace","question_key":"0:0","gallery_slot":0,"photo":other_photo}}
                for forbidden in ("worker","foreign","guest","mobile"):
                    await call(control.manage_report_change,change_path,tokens[forbidden],manage,403)
                    await call(control.manage_report_get,get_path,tokens[forbidden],{"id":cid},403)
                before_bytes=(await call(control.manage_report_photo,photo_path,hr_token,{"id":cid,"photo_id":ids[0]})).body
                # Direct administrator edits and void remain disabled.
                for disabled in ("edit", "void"):
                    denied=await call(control.manage_report_change,change_path,hr_token,
                        {"id":cid,"revision":0,"action":disabled,"reason":"Rollback regression"},403)
                    assert denied["error"]=="report_action_disabled"
                await call(control.manage_report_change,change_path,hr_token,manage,403)
                await call(control.manage_report_change,change_path,hr_token,
                    {"id":cid,"revision":0,"action":"trash","reason":"Invalid payload","answers":{}},400)
                assert await conn.fetchval("SELECT report_revision FROM control_checks WHERE id=$1",cid)==0
                assert await conn.fetchval("SELECT count(*) FROM control_report_versions WHERE check_id=$1",cid)==0
                assert (await call(control.manage_report_photo,photo_path,hr_token,{"id":cid,"photo_id":ids[0]})).body==before_bytes
                # Create legacy states via private implementation only, as upgrade fixtures.
                from functools import partial
                legacy_change=partial(control._apply_report_change, allow_legacy=True)
                edited=await call(legacy_change,change_path,hr_token,manage)
                assert edited=={"id":cid,"revision":1,"state":"active","score":100.0}
                await call(legacy_change,change_path,hr_token,manage,409)
                changed=(await call(control.check_report,"checks/report",tokens["admin"],{"id":cid}))["report"]
                assert changed["score"]==100 and changed["report_revision"]==1 and changed["summary"]["failed"]==0
                assert not await conn.fetchval("SELECT report_active FROM control_tasks WHERE id=$1",tid)
                assert await conn.fetchval("SELECT count(*) FROM control_task_photos WHERE task_id=$1",tid)==2
                assert not any(t["id"]==tid for t in (await call(control.list_tasks,"tasks",tokens["worker"],{}))["tasks"])
                history=await call(control.manage_report_version,version_path,hr_token,{"id":cid,"revision":1})
                assert history["before_answers"]==answers and history["before_score"]==0 and history["after_score"]==100
                assert [p["id"] for p in history["photos"]]==ids
                old_photo=await call(control.manage_report_photo,photo_path,hr_token,{"id":cid,"photo_id":ids[0],"revision":1})
                assert old_photo.body==before_bytes
                new_photo=await call(control.manage_report_photo,photo_path,hr_token,{"id":cid,"photo_id":ids[0]})
                assert new_photo.body!=before_bytes
                for expected,action,state in [(1,"void","void"),(2,"trash","trash"),(3,"restore","active")]:
                    item=await call(legacy_change if action=="void" else control.manage_report_change,change_path,tokens["admin"],
                        {"id":cid,"revision":expected,"action":action,"reason":"CI lifecycle"})
                    assert item["state"]==state and item["revision"]==expected+1
                    await call(control.check_report,"checks/report",tokens["worker"],{"id":cid},200 if state=="active" else 404)
                    await call(control.report_photo,"checks/report/photo",tokens["worker"],{"id":cid,"photo_id":ids[0]},200 if state=="active" else 404)
                    listed=await call(control.manage_report_list,"reports/manage/list",hr_token,{"state":state})
                    assert cid in {r["id"] for r in listed["reports"]}
                    if state!="active":
                        visible=await call(control.list_checks,"checks",tokens["worker"],{})
                        assert cid not in {r["id"] for r in visible["checks"]}
                rework=await call(control.manage_report_change,change_path,hr_token,
                    {"id":cid,"revision":4,"action":"rework","reason":"Перепроверьте температуру"})
                assert rework["state"]=="rework" and rework["revision"]==5
                await call(control.check_report,"checks/report",tokens["worker"],{"id":cid},404)
                await call(control.check_draft,"checks/draft",tokens["mobile"],{"id":cid},404)
                visible=await call(control.list_checks,"checks",tokens["worker"],{})
                returned=next(c for c in visible["checks"] if c["id"]==cid)
                assert returned["rework_reason"]=="Перепроверьте температуру"
                restored=await call(control.check_draft,"checks/draft",tokens["worker"],{"id":cid})
                assert restored["draft"]["answers"]==manage["answers"]
                saved=await call(control.check_draft,"checks/draft/save",tokens["worker"],{"id":cid,
                    "revision":restored["revision"],"draft":{"answers":answers,"comments":{"0:0":"Отклонение"},"index":0}})
                result=await call(control.complete_check,"checks/complete",tokens["worker"],
                    {"id":cid,"revision":saved["revision"],"answers":answers})
                assert result=={"score":0,"violations":1}
                assert await conn.fetchval("SELECT completed_at FROM control_checks WHERE id=$1",cid)==completed_at
                assert await conn.fetchval("SELECT report_revision FROM control_checks WHERE id=$1",cid)==6
                new_task=await conn.fetchval("SELECT id FROM control_tasks WHERE check_id=$1 AND report_active",cid)
                assert new_task!=tid
                assert await conn.fetchval("SELECT count(*) FROM control_report_versions WHERE check_id=$1",cid)==6
                assert await conn.fetchval("SELECT count(*) FROM control_report_version_photos p JOIN control_report_versions v ON v.id=p.version_id WHERE v.check_id=$1",cid)==6*len(ids)
                print("CONTROL 5.2 report revisions, archival, photo history, HR access and exclusive auditor rework verified")
                # A guest audit must remain private on rework, even for an administrator's mobile session.
                guest_definition={"title":"CI гостевой визит","category":"mystery_guest","sections":[{"title":"Сервис","questions":[
                    {"text":"Приветствие","type":"yes_no_na","weight":1,"required":True,"critical":True}]}]}
                gt=await call(control.save_template,"templates/save",tokens["admin"],guest_definition)
                gc=await call(control.assign_check,"checks/assign",tokens["admin"],
                    {"restaurant_key":"lifecycle-a","template_id":gt["id"],"version":gt["version"],
                     "due_at":"2090-03-01T12:00:00+03:00","guest_id":"981004"},201)
                gid=gc["id"]
                ganswers={"0:0":{"value":"no","comment":"Проверка сервиса"}}
                gdraft={"answers":ganswers,"comments":{"0:0":"Проверка сервиса"},"index":0}
                gs=await call(control.check_draft,"checks/draft/save",tokens["guest"],{"id":gid,"revision":0,"draft":gdraft})
                g1=await call(control.upload_check_photo,"checks/photo",tokens["guest"],{"id":gid,"revision":gs["revision"],"question_key":"0:0","photo":photo,"gallery_slot":0})
                g2=await call(control.upload_check_photo,"checks/photo",tokens["guest"],{"id":gid,"revision":g1["revision"],"question_key":"0:0","photo":other_photo,"gallery_slot":1})
                gp={"id":gid,"photo_id":str(g2["id"]),"revision":g2["revision"]}
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["worker"],gp,404)
                guest_meta=await call(control.check_draft,"checks/draft",tokens["guest"],{"id":gid})
                assert len(guest_meta["photos"])==2 and all(item["can_delete"] is True for item in guest_meta["photos"])
                gdel=await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["guest"],gp)
                assert gdel["remaining"]==1
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["guest"],gp,409)
                await call(control.complete_check,"checks/complete",tokens["guest"],{"id":gid,"revision":gdel["revision"],"answers":ganswers})
                await call(control.delete_draft_check_photo,"checks/draft/photo/delete",tokens["guest"],{"id":gid,"photo_id":str(g1["id"]),"revision":gdel["revision"]},409)
                gr=await call(control.manage_report_change,change_path,hr_token,
                    {"id":gid,"revision":0,"action":"rework","reason":"Уточните приветствие"})
                assert gr["state"]=="rework"
                for denied in ("worker","foreign","mobile"):
                    await call(control.check_draft,"checks/draft",tokens[denied],{"id":gid},404)
                    listed=await call(control.list_checks,"checks",tokens[denied],{})
                    assert gid not in {r["id"] for r in listed["checks"]}
                await call(control.check_report,"checks/report",tokens["guest"],{"id":gid},404)
                guest_list=await call(control.list_checks,"checks",tokens["guest"],{})
                guest_return=next(r for r in guest_list["checks"] if r["id"]==gid)
                assert guest_return["rework_reason"]=="Уточните приветствие"
                gd=await call(control.check_draft,"checks/draft",tokens["guest"],{"id":gid})
                assert gd["draft"]["answers"]==ganswers
                gfixed={"0:0":{"value":"yes","comment":"Уточнено"}}
                gs=await call(control.check_draft,"checks/draft/save",tokens["guest"],{"id":gid,"revision":gd["revision"],
                    "draft":{"answers":gfixed,"comments":{"0:0":"Уточнено"},"index":0}})
                await call(control.complete_check,"checks/complete",tokens["guest"],{"id":gid,"revision":gs["revision"],"answers":gfixed})
                guest_report=(await call(control.check_report,"checks/report",tokens["worker"],{"id":gid}))["report"]
                assert guest_report["score"]==100 and "guest_id" not in guest_report and "completed_by" not in guest_report
                assert "CI guest" not in json.dumps(guest_report)
                await call(control.manage_report_get,get_path,tokens["worker"],{"id":gid},403)
                # Mobile 5.3: start from catalog, reuse pending visits, prevent cross-auditor edits.
                await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,permissions)
                    VALUES (981006,'CI auditor','lifecycle-auditor','Аудитор','lifecycle-a','{"control_access":true}'),
                    (981007,'CI second auditor','lifecycle-auditor2','Аудитор','lifecycle-a','{"control_access":true}'),
                    (981008,'CI auditor denied','lifecycle-auditor3','Аудитор','lifecycle-a','{}')""")
                for name,uid,ch in [("auditor",981006,"g"),("auditor2",981007,"h"),("denied",981008,"i")]:
                    tokens[name]=ch*64
                    await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'mobile')",
                        hashlib.sha256(tokens[name].encode()).hexdigest(),uid)
                catalog_path="checks/self-catalog"
                self_path="checks/self-start"
                auditor_cat=await call(control.self_start_catalog,catalog_path,tokens["auditor"],{})
                assert [r["key"] for r in auditor_cat["restaurants"]]==["lifecycle-a"]
                assert t["id"] in {r["id"] for r in auditor_cat["templates"]}
                assert gt["id"] not in {r["id"] for r in auditor_cat["templates"]}
                guest_cat=await call(control.self_start_catalog,catalog_path,tokens["guest"],{})
                assert {"lifecycle-a","lifecycle-b"} <= {r["key"] for r in guest_cat["restaurants"]}
                assert gt["id"] in {r["id"] for r in guest_cat["templates"]}
                assert all(r["category"]=="mystery_guest" for r in guest_cat["templates"])
                self_payload={"restaurant_key":"lifecycle-a","template_id":t["id"],"version":t["version"]}
                for forbidden in ("admin","denied"):
                    await call(control.self_start_catalog,catalog_path,tokens[forbidden],{},403)
                    await call(control.self_start_check,self_path,tokens[forbidden],self_payload,403)
                worker_profile = await call(control.me,"me",tokens["worker"],{})
                assert worker_profile["can_self_start"] and not worker_profile["can_assign"]
                worker_catalog = await call(control.self_start_catalog,catalog_path,tokens["worker"],{})
                assert [r["key"] for r in worker_catalog["restaurants"]] == ["lifecycle-a"]
                assert all(row["category"] != "mystery_guest" for row in worker_catalog["templates"])
                await call(control.self_start_check,self_path,tokens["foreign"],self_payload,404)
                staff_start = await call(control.self_start_check,self_path,tokens["worker"],self_payload,201)
                staff_id = staff_start["check"]["id"]
                assert await conn.fetchval("SELECT self_started_by FROM control_checks WHERE id=$1",staff_id)==981002
                staff_resume = await call(control.self_start_check,self_path,tokens["worker"],self_payload)
                assert staff_resume["resumed"] and staff_resume["check"]["id"]==staff_id
                sd = await call(control.check_draft,"checks/draft/save",tokens["worker"],{"id":staff_id,"revision":0,
                    "draft":{"answers":answers,"comments":{"0:0":"Отклонение"},"index":0}})
                sp = await call(control.upload_check_photo,"checks/photo",tokens["worker"],dict(upload,id=staff_id,revision=sd["revision"]))
                await call(control.complete_check,"checks/complete",tokens["worker"],{"id":staff_id,"revision":sp["revision"],"answers":answers})
                await call(control.self_start_check,self_path,tokens["auditor"],dict(self_payload,restaurant_key="lifecycle-b"),404)
                await call(control.self_start_check,self_path,tokens["guest"],self_payload,404)
                await call(control.self_start_check,self_path,tokens["auditor"],dict(self_payload,template_id=gt["id"],version=gt["version"]),404)
                await call(control.self_start_check,self_path,tokens["auditor"],dict(self_payload,guest_id=981004),400)
                await call(control.self_start_check,self_path,tokens["auditor"],dict(self_payload,version=999),409)
                created=await call(control.self_start_check,self_path,tokens["auditor"],self_payload,201)
                scid=created["check"]["id"]
                assert not created["resumed"] and created["check"]["definition"]==dict(definition,receipt_required=False)
                assert await conn.fetchval("SELECT self_started_by FROM control_checks WHERE id=$1",scid)==981006
                repeated=await call(control.self_start_check,self_path,tokens["auditor"],self_payload)
                assert repeated["resumed"] and repeated["check"]["id"]==scid
                other=await call(control.self_start_check,self_path,tokens["auditor2"],self_payload,201)
                assert other["check"]["id"]!=scid
                for denied in ("worker","foreign","auditor2","mobile","guest"):
                    await call(control.check_draft,"checks/draft",tokens[denied],{"id":scid},404)
                    await call(control.upload_check_photo,"checks/photo",tokens[denied],dict(upload,id=scid,revision=0),404)
                    await call(control.complete_check,"checks/complete",tokens[denied],{"id":scid,"revision":0,"answers":answers},404)
                    rows=await call(control.list_checks,"checks",tokens[denied],{})
                    assert scid not in {r["id"] for r in rows["checks"]}
                sd=await call(control.check_draft,"checks/draft",tokens["auditor"],{"id":scid})
                assert sd["revision"]==0 and sd["draft"] is None
                sd=await call(control.check_draft,"checks/draft/save",tokens["auditor"],{"id":scid,"revision":0,
                    "draft":{"answers":answers,"comments":{"0:0":"Отклонение"},"index":0}})
                sp=await call(control.upload_check_photo,"checks/photo",tokens["auditor"],dict(upload,id=scid,revision=sd["revision"]))
                await call(control.report_photo,"checks/report/photo",tokens["worker"],{"id":scid,"photo_id":str(sp["id"])},404)
                await call(control.complete_check,"checks/complete",tokens["auditor"],{"id":scid,"revision":sp["revision"],"answers":answers})
                sr=(await call(control.check_report,"checks/report",tokens["worker"],{"id":scid}))["report"]
                assert sr["score"]==0 and "self_started_by" not in sr
                newer=await call(control.self_start_check,self_path,tokens["auditor"],self_payload,201)
                assert newer["check"]["id"]!=scid
                # A guest may select a published guest visit and resume the same private visit.
                guest_payload={"restaurant_key":"lifecycle-a","template_id":gt["id"],"version":gt["version"]}
                remote=await call(control.self_start_check,self_path,tokens["guest"],dict(guest_payload,restaurant_key="lifecycle-b"),201)
                remote_id=remote["check"]["id"]
                assert remote["check"]["restaurant_key"]=="lifecycle-b"
                await call(control.check_draft,"checks/draft",tokens["guest"],{"id":remote_id})
                await call(control.check_draft,"checks/draft",tokens["worker"],{"id":remote_id},404)
                await call(control.self_start_check,self_path,tokens["guest"],dict(guest_payload,restaurant_key="nonexistent-ci-restaurant"),404)
                gself=await call(control.self_start_check,self_path,tokens["guest"],guest_payload,201)
                sgid=gself["check"]["id"]
                assert await conn.fetchval("SELECT guest_id FROM control_checks WHERE id=$1",sgid)==981004
                resumed=await call(control.self_start_check,self_path,tokens["guest"],guest_payload)
                assert resumed["resumed"] and resumed["check"]["id"]==sgid
                await call(control.check_draft,"checks/draft",tokens["worker"],{"id":sgid},404)
                await call(control.check_draft,"checks/draft",tokens["guest"],{"id":sgid})
                assert sgid not in {r["id"] for r in (await call(control.list_checks,"checks",tokens["mobile"],{}))["checks"]}
                print("CONTROL 5.3 direct start, duplicate prevention, exclusive ownership, template and restaurant scope verified")
                # CONTROL 5.4: the desktop registry shows even unfinished private audits to HR/admin.
                registry_path="checks/registry"
                pending_id=newer["check"]["id"]
                pending_rows=(await call(control.check_registry,registry_path,hr_token,{"mode":"pending"}))["checks"]
                assert {pending_id,sgid,other["check"]["id"]} <= {r["id"] for r in pending_rows}
                assert all(r["completed_at"] is None and "guest_id" not in r and "self_started_by" not in r for r in pending_rows)
                completed_rows=(await call(control.check_registry,registry_path,tokens["admin"],{"mode":"completed"}))["checks"]
                assert scid in {r["id"] for r in completed_rows} and pending_id not in {r["id"] for r in completed_rows}
                filtered=(await call(control.check_registry,registry_path,hr_token,{"mode":"all","search":str(sgid)}))["checks"]
                assert [r["id"] for r in filtered]==[sgid]
                await call(control.check_registry,registry_path,tokens["guest"],{"mode":"all"},403)
                await call(control.check_registry,registry_path,tokens["mobile"],{"mode":"all"},403)
                await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,981002,'desktop')",
                    hashlib.sha256(("j"*64).encode()).hexdigest())
                worker_desktop="j"*64
                scoped=(await call(control.check_registry,registry_path,worker_desktop,{"mode":"all"}))["checks"]
                assert pending_id not in {r["id"] for r in scoped} and sgid not in {r["id"] for r in scoped}
                await call(control.check_registry,registry_path,worker_desktop,{"mode":"trash"},403)
                pending_draft=await call(control.check_draft,"checks/draft",tokens["auditor"],{"id":pending_id})
                sd=await call(control.check_draft,"checks/draft/save",tokens["auditor"],{"id":pending_id,
                    "revision":pending_draft["revision"],"draft":{"answers":answers,"comments":{"0:0":"Отклонение"},"index":0}})
                sp=await call(control.upload_check_photo,"checks/photo",tokens["auditor"],dict(upload,id=pending_id,revision=sd["revision"]))
                removal={"id":pending_id,"revision":0,"action":"trash","reason":"Удаление из реестра проверок"}
                await call(control.manage_report_change,change_path,worker_desktop,removal,403)
                deleted=await call(control.manage_report_change,change_path,hr_token,removal)
                assert deleted["state"]=="trash" and deleted["revision"]==1
                await call(control.manage_report_change,change_path,hr_token,removal,409)
                await call(control.check_draft,"checks/draft/save",tokens["auditor"],{"id":pending_id,
                    "revision":sp["revision"],"draft":{"answers":answers,"comments":{"0:0":"Отклонение"},"index":0}},404)
                await call(control.complete_check,"checks/complete",tokens["auditor"],{"id":pending_id,"revision":sp["revision"],"answers":answers},404)
                await call(control.draft_check_photo,"checks/draft/photo",tokens["auditor"],{"id":pending_id,"photo_id":str(sp["id"])},404)
                trash=(await call(control.check_registry,registry_path,hr_token,{"mode":"trash"}))["checks"]
                assert pending_id in {r["id"] for r in trash}
                restore={"id":pending_id,"revision":1,"action":"restore","reason":"Восстановление"}
                restored=await call(control.manage_report_change,change_path,hr_token,restore)
                assert restored["state"]=="active"
                sd=await call(control.check_draft,"checks/draft",tokens["auditor"],{"id":pending_id})
                assert sd["revision"]==sp["revision"]+2 and sd["draft"]["answers"]==answers
                assert len(sd["photos"])==1
                await call(control.check_draft,"checks/draft/save",tokens["auditor"],{"id":pending_id,
                    "revision":sp["revision"],"draft":{"answers":answers,"comments":{"0:0":"Отклонение"},"index":0}},409)
                await call(control.manage_report_change,change_path,hr_token,dict(removal,revision=2))
                duplicate=await call(control.self_start_check,self_path,tokens["auditor"],self_payload,201)
                assert duplicate["check"]["id"]!=pending_id
                await call(control.manage_report_change,change_path,hr_token,dict(restore,revision=3),409)
                # The guest's unfinished private visit can also be cancelled and restored.
                guest_removed=await call(control.manage_report_change,change_path,hr_token,{"id":sgid,"revision":0,"action":"trash","reason":"Отмена визита"})
                assert guest_removed["state"]=="trash"
                await call(control.check_draft,"checks/draft",tokens["guest"],{"id":sgid},404)
                await call(control.manage_report_change,change_path,hr_token,{"id":sgid,"revision":1,"action":"restore","reason":"Восстановление визита"})
                await call(control.check_draft,"checks/draft",tokens["guest"],{"id":sgid})
                # A returned audit must restore to rework, not be converted into an ordinary draft.
                returned=await call(legacy_change,change_path,hr_token,{"id":gid,"revision":2,"action":"rework","reason":"Уточнить"})
                assert returned["state"]=="rework"
                await call(control.manage_report_change,change_path,hr_token,{"id":gid,"revision":3,"action":"trash","reason":"Отмена"})
                restored=await call(control.manage_report_change,change_path,hr_token,{"id":gid,"revision":4,"action":"restore","reason":"Восстановить"})
                assert restored["state"]=="rework"
                await call(control.check_draft,"checks/draft",tokens["guest"],{"id":gid})
                await call(control.check_draft,"checks/draft",tokens["worker"],{"id":gid},404)
                print("CONTROL 5.4 registry, unfinished deletion, archived draft restoration and stale revision rejection verified")
                # Simulate the real 2.0 schema data on an unfinished audit.
                from pathlib import Path
                legacy_definition={"title":"Legacy audit","category":"audit","sections":[{"title":"Kitchen",
                    "questions":[{"text":"Clean","type":"yes_no_na","weight":1,"required":True}]}]}
                legacy_template=await call(control.save_template,"templates/save",tokens["admin"],legacy_definition)
                legacy=await call(control.assign_check,"checks/assign",tokens["mobile"],
                    {"restaurant_key":"lifecycle-a","template_id":legacy_template["id"],"version":legacy_template["version"],
                     "due_at":"2090-02-01T12:00:00+03:00"},201)
                lid=legacy["id"]
                await conn.execute("""INSERT INTO control_check_drafts(check_id,user_id,answers,revision)
                    VALUES($1,981001,'{"0:0":"yes"}',2),($1,981002,'{"0:0":"no"}',5)""",lid)
                migration=(Path(__file__).resolve().parents[1]/"database"/"023_control_private_drafts.sql").read_text(encoding="utf-8")
                await conn.execute(migration)
                await conn.execute(migration)
                admin_draft=await call(control.check_draft,"checks/draft",tokens["mobile"],{"id":lid})
                worker_draft=await call(control.check_draft,"checks/draft",tokens["worker"],{"id":lid})
                assert admin_draft["revision"]==worker_draft["revision"]==5
                assert admin_draft["draft"]["answers"]=={"0:0":{"value":"yes","comment":""}}
                assert worker_draft["draft"]["answers"]=={"0:0":{"value":"no","comment":""}}
                await call(control.check_draft,"checks/draft",tokens["foreign"],{"id":lid},404)
                await call(control.complete_check,"checks/complete",tokens["worker"],
                    {"id":lid,"revision":5,"answers":admin_draft["draft"]["answers"]},409)
                result=await call(control.complete_check,"checks/complete",tokens["worker"],
                    {"id":lid,"revision":5,"answers":worker_draft["draft"]["answers"]})
                assert result=={"score":0,"violations":1}
                assert await conn.fetchval("SELECT count(*) FROM control_check_drafts WHERE check_id=$1",lid)==0
                print("CONTROL 2.0 upgrade: separate legacy drafts restored, no cross-user overwrite, completion cleanup verified")
                # A standards specialist without a home restaurant can self-start
                # with the existing network grant, but cannot assign other people.
                await conn.execute("""
                    INSERT INTO users(user_id,full_name,login,position,permissions)
                    VALUES (981009,'CI standards specialist','lifecycle-standards','Специалист по стандартам',
                        '{"control_access":true,"control_view_all":true}')
                """)
                specialist_token = "m"*64
                await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,981009,'mobile')",
                    hashlib.sha256(specialist_token.encode()).hexdigest())
                specialist = await call(control.me,"me",specialist_token,{})
                assert specialist["can_self_start"] and not specialist["can_assign"]
                await conn.execute("""
                    INSERT INTO restaurants(key,name,force_status)
                    VALUES ('lifecycle-closed','CI closed','closed'),('lifecycle-office','Офис','open')
                """)
                catalog = await call(control.self_start_catalog,catalog_path,specialist_token,{})
                keys = {r["key"] for r in catalog["restaurants"]}
                assert {"lifecycle-a","lifecycle-b"} <= keys
                assert not keys & {"lifecycle-closed","lifecycle-office"}
                assert legacy_template["id"] in {r["id"] for r in catalog["templates"]}
                assert all(r["category"]!="mystery_guest" for r in catalog["templates"])
                body = {"restaurant_key":"lifecycle-b","template_id":legacy_template["id"],"version":legacy_template["version"]}
                result = await call(control.self_start_check,self_path,specialist_token,body,201)
                own_id = result["check"]["id"]
                assert await conn.fetchval("SELECT self_started_by FROM control_checks WHERE id=$1",own_id)==981009
                await call(control.check_draft,"checks/draft",tokens["foreign"],{"id":own_id},404)
                staff_answers = {"0:0":{"value":"yes","comment":""}}
                staff_draft = await call(control.check_draft,"checks/draft/save",specialist_token,
                    {"id":own_id,"revision":0,"draft":{"answers":staff_answers,"comments":{},"index":0}})
                done = await call(control.complete_check,"checks/complete",specialist_token,
                    {"id":own_id,"revision":staff_draft["revision"],"answers":staff_answers})
                assert done["score"]==100


        finally:
            await tx.rollback()
            await conn.close()
    asyncio.run(run())


def test_guest_onboarding_and_access_revocation(monkeypatch):
    """Real employee create/update handlers and CONTROL login/assignment on disposable PostgreSQL."""
    dsn = os.getenv("CONTROL_TEST_DSN")
    if not dsn:
        pytest.skip("CONTROL_TEST_DSN is not configured")
    import psycopg2
    from contextlib import contextmanager
    from routes import users, auth
    from app import _json_dumps
    from aiohttp import web

    @contextmanager
    def connection():
        conn = psycopg2.connect(dsn)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    monkeypatch.setattr(users, "get_conn", connection)
    monkeypatch.setattr(auth, "get_conn", connection)
    monkeypatch.setenv("CONTROL_GUEST_ALIAS_SECRET", "guest-onboarding-ci-only")
    admin_id = 982001
    manager_id = 982002
    admin = {"user_id":admin_id,"is_super_admin":True,"is_admin":True}
    monkeypatch.setattr(users, "get_admin_user", AsyncMock(return_value=(admin, None)))
    monkeypatch.setattr(control, "get_client_ip", lambda request: "192.0.2.55")
    monkeypatch.setattr(auth, "get_client_ip", lambda request: "192.0.2.56")

    async def run():
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=3)
        uid = None
        tid = None
        cid = None
        token_admin = "f"*64
        token_manager = "g"*64
        password = "CI-only-guest-password"
        def req(path, body, token=""):
            return SimpleNamespace(app={},path=path,remote="192.0.2.55",
                headers={"Authorization":"Bearer "+token},json=AsyncMock(return_value=body))
        async def call(handler, path, body, token="", status=200):
            result = await handler(req(path,body,token))
            assert result.status == status, (path,result.status,result.text)
            return json.loads(result.text)

        try:
            await pool.execute("INSERT INTO restaurants(key,name) VALUES ('guest-onboard-ci','Guest onboarding CI')")
            await pool.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,is_super_admin,permissions)
                VALUES (982001,'CI administrator','guest-ci-admin','Администратор','guest-onboard-ci',true,true,'{}'),
                (982002,'CI manager','guest-ci-manager','УС','guest-onboard-ci',true,false,
                 '{"control_access":true,"control_manage":true}')""")
            for token, actor in [(token_admin,admin_id),(token_manager,manager_id)]:
                await pool.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'mobile')",
                    hashlib.sha256(token.encode()).hexdigest(),actor)
            with patch.object(control.db,"get_pool",return_value=pool):
                created = await call(users.handle_admin_user_create,"/api/admin/user/create",
                    {"full_name":"CI Guest Onboarding","password":password,"position":"Тайный гость","restaurant_key":"guest-onboard-ci"})
                uid = created["user"]["user_id"]
                login = created["user"]["login"]
                row = await pool.fetchrow("SELECT permissions,is_admin,is_super_admin FROM users WHERE user_id=$1",uid)
                assert json.loads(row["permissions"]) == {"control_access":True}
                assert not row["is_admin"] and not row["is_super_admin"]
                named = await call(control.list_guests,"/api/control/guests",{},token_admin)
                assert {"id":str(uid),"name":"CI Guest Onboarding"} in named["guests"]
                anonymous = await call(control.list_guests,"/api/control/guests",{},token_manager)
                alias = control.guest_alias(uid)
                assert {"id":alias,"name":"Тайный гость "+alias[:10]} in anonymous["guests"]
                assert all(g["name"]!="CI Guest Onboarding" and g["id"]!=str(uid) for g in anonymous["guests"])
                credentials = {"login":login,"password":password}
                access = await call(control.login,"/api/control/mobile/login",credentials)
                guest_token = access["token"]
                assert access["client_kind"]=="mobile"
                # An existing valid bearer is upgraded to a recovery cookie, not a new session.
                cookie_name=control.SESSION_COOKIE_NAMES["mobile"]
                recovery=req("/api/control/me",{},guest_token)
                recovery.headers.update({"X-Control-Session":"mobile","Sec-Fetch-Site":"same-origin"})
                profile=await control.me(recovery)
                assert profile.status==200 and profile.cookies[cookie_name].value==guest_token
                recovery.headers.pop("Authorization")
                recovery.cookies={cookie_name:guest_token}
                recovery.path="/api/control/session/resume"
                resumed=await control.resume_session(recovery)
                assert resumed.status==200 and json.loads(resumed.text)==access
                assert await pool.fetchval("SELECT count(*) FROM control_sessions WHERE user_id=$1",uid)==1
                recovery.headers["X-Control-Session"]="desktop"
                recovery.cookies[control.SESSION_COOKIE_NAMES["desktop"]]=guest_token
                assert (await control.resume_session(recovery)).status==401
                recovery.headers["X-Control-Session"]="mobile"
                digest=hashlib.sha256(guest_token.encode()).hexdigest()
                expires=await pool.fetchval("SELECT expires_at FROM control_sessions WHERE token_hash=$1",digest)
                await pool.execute("UPDATE control_sessions SET expires_at=NOW()-INTERVAL '1 second' WHERE token_hash=$1",digest)
                assert (await control.resume_session(recovery)).status==401
                await pool.execute("UPDATE control_sessions SET expires_at=$2 WHERE token_hash=$1",digest,expires)
                assert (await control.resume_session(recovery)).status==200
                await call(auth.handle_auth_login_staff,"/api/auth/login",credentials,status=403)
                await call(auth.handle_auth_login_admin,"/api/admin/login",credentials,status=403)
                await call(control.list_guests,"/api/control/guests",{},guest_token,status=403)
                tid = await pool.fetchval("INSERT INTO control_templates(title,created_by) VALUES ('Guest CI',$1) RETURNING id",admin_id)
                definition={"title":"Guest CI","category":"mystery_guest","sections":[{"title":"Guest","questions":[
                    {"text":"Service","type":"yes_no_na","weight":1,"required":True}]}]}
                await pool.execute("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,1,$2::jsonb)",tid,json.dumps(definition))
                assignment={"restaurant_key":"guest-onboard-ci","template_id":tid,"version":1,"due_at":"2090-04-01T12:00:00+03:00","guest_id":alias}
                assigned=await call(control.assign_check,"/api/control/checks/assign",assignment,token_manager,201)
                cid=assigned["id"]
                checks=await call(control.list_checks,"/api/control/checks",{},guest_token)
                assert [c["id"] for c in checks["checks"]]==[cid]
                # No report before completion; a guest sees only their own completed audit.
                await call(control.operational_report,"/api/control/checks/operational",{"id":cid},guest_token,404)
                marker="Synthetic private comment for review test"
                answers={"0:0":{"value":"yes","comment":marker}}
                image=io.BytesIO()
                Image.new("RGB",(32,24),"orange").save(image,format="PNG")
                before_id=await pool.fetchval("""INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content)
                    VALUES($1,'0:0',$2,'image/png',$3) RETURNING id""",cid,uid,image.getvalue())
                saved=await call(control.check_draft,"/api/control/checks/draft/save",
                    {"id":cid,"revision":0,"draft":{"answers":answers,"comments":{"0:0":marker},"index":0}},guest_token)
                await call(control.complete_check,"/api/control/checks/complete",
                    {"id":cid,"revision":saved["revision"],"answers":answers},guest_token)
                report=(await call(control.operational_report,"/api/control/checks/operational",
                    {"id":cid},guest_token))["report"]
                assert report["schema_version"]=="operational-3.0"
                assert report["score"]==100 and report["summary"]["passed"]==1
                assert len(report["history"])==1 and report["delta_pp"] is None
                assert report["auditor_identity"]=="hidden"
                assert "guest_id" not in report and "completed_by" not in report
                manager_report=(await call(control.operational_report,"/api/control/checks/operational",
                    {"id":cid},token_manager))["report"]
                assert manager_report["score"]==100
                assert manager_report["restaurant_name"]=="Guest onboarding CI"
                assert not manager_report["privacy_pending"] and not manager_report["review_required"]
                assert "privacy_review" not in manager_report
                assert manager_report["sections"][0]["items"][0]["comment"]==marker
                assert manager_report["sections"][0]["items"][0]["photo_id"]==str(before_id)
                photo_body={"id":cid,"photo_id":str(before_id)}
                assert (await control.report_photo(req("/api/control/checks/report/photo",photo_body,token_manager))).status==200
                assert (await control.report_photo(req("/api/control/checks/report/photo",photo_body,guest_token))).status==200
                legacy=await call(control.check_report,"/api/control/checks/report",{"id":cid},token_manager)
                assert marker in json.dumps(legacy)
                manager_desktop="m"*64
                await pool.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'desktop')",
                    hashlib.sha256(manager_desktop.encode()).hexdigest(),manager_id)
                task=await pool.fetchval("""INSERT INTO control_tasks(check_id,question_key,description,assignee_id)
                    VALUES($1,'0:0','Synthetic correction fixture',$2) RETURNING id""",cid,manager_id)
                from routes import control_operational_pdf
                real_renderer=control_operational_pdf.render_operational_pdf
                seen=[]
                def render(data,evidence):
                    seen.append((data,evidence))
                    return real_renderer(data,evidence)
                with patch.object(control_operational_pdf,"render_operational_pdf",side_effect=render):
                    response=await control.operational_report(req("/api/control/checks/operational/pdf",{"id":cid},token_manager))
                    assert response.status==200 and response.body.startswith(b"%PDF-")
                    assert ("before",str(before_id)) in seen[-1][1] and marker in json.dumps(seen[-1][0])
                after_id=await pool.fetchval("""INSERT INTO control_task_photos(task_id,uploaded_by,content_type,content)
                    VALUES($1,$2,'image/png',$3) RETURNING id""",task,manager_id,image.getvalue())
                after_body={"id":task,"kind":"after","photo_id":str(after_id)}
                assert (await control.operational_evidence_photo(req("/api/control/checks/operational/evidence",after_body,manager_desktop))).status==200
                assert (await control.task_evidence_photo(req("/api/control/tasks/evidence/photo",after_body,manager_desktop))).status==200
                await pool.execute("""INSERT INTO control_task_history(task_id,actor_id,action,details)
                    VALUES($1,$2,'review',$3::jsonb)""",task,manager_id,json.dumps({"comment":marker}))
                history=await call(control.task_history,"/api/control/tasks/history",{"id":task},manager_desktop)
                assert marker in json.dumps(history)
                reviewer="r"*64
                await pool.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'desktop')",
                    hashlib.sha256(reviewer.encode()).hexdigest(),admin_id)
                await call(control.review_guest_report,"/api/control/checks/operational/review",{"id":cid,"approved":False},token_admin,403)
                await call(control.review_guest_report,"/api/control/checks/operational/review",{"id":cid,"approved":False},reviewer,410)
                assert (await control.report_photo(req("/api/control/checks/report/photo",photo_body,token_manager))).status==200
                assert await pool.fetchval("SELECT score FROM control_checks WHERE id=$1",cid)==100
                print("Immediate guest report: photos, PDF, correction comments and retired review verified")


                # Simulate the already-created employee without permission; only explicit restoration is allowed.
                await call(users.handle_admin_user_update,"/api/admin/user/update",{"user_id":uid,"updates":{"guest_control_access":False}})
                assert await pool.fetchval("SELECT count(*) FROM control_sessions WHERE user_id=$1",uid)==0
                assert (await control.resume_session(recovery)).status==401
                await call(control.list_checks,"/api/control/checks",{},guest_token,status=403)
                await call(control.operational_report,"/api/control/checks/operational",{"id":cid},guest_token,status=403)
                await call(control.login,"/api/control/mobile/login",credentials,status=401)
                hidden=await call(control.list_guests,"/api/control/guests",{},token_admin)
                assert all(g["id"]!=str(uid) for g in hidden["guests"])
                await call(control.assign_check,"/api/control/checks/assign",{**assignment,"due_at":"2090-04-02T12:00:00+03:00"},token_manager,400)
                await call(users.handle_admin_user_update,"/api/admin/user/update",{"user_id":uid,"updates":{"guest_control_access":True}})
                assert await pool.fetchval("SELECT permissions->>'control_access' FROM users WHERE user_id=$1",uid)=="true"
                await call(control.login,"/api/control/mobile/login",credentials)
                restored=await call(control.list_guests,"/api/control/guests",{},token_admin)
                assert any(g["id"]==str(uid) for g in restored["guests"])
                print("Guest onboarding: real create, anonymous assignment, CONTROL-only login, revocation and restoration verified")
        finally:
            if cid is not None:
                await pool.execute("DELETE FROM control_task_history WHERE task_id IN (SELECT id FROM control_tasks WHERE check_id=$1)",cid)
                await pool.execute("DELETE FROM control_tasks WHERE check_id=$1",cid)
                await pool.execute("DELETE FROM control_checks WHERE id=$1",cid)
            if tid is not None:
                await pool.execute("DELETE FROM control_template_versions WHERE template_id=$1",tid)
                await pool.execute("DELETE FROM control_templates WHERE id=$1",tid)
            await pool.execute("DELETE FROM admin_audit WHERE admin_id=$1",admin_id)
            if uid is not None:
                await pool.execute("DELETE FROM users WHERE user_id=$1",uid)
                await pool.execute("DELETE FROM control_guest_identity_history WHERE user_id=$1",uid)
            await pool.execute("DELETE FROM users WHERE user_id IN (982001,982002)")
            await pool.execute("DELETE FROM restaurants WHERE key='guest-onboard-ci'")
            await pool.close()

    asyncio.run(run())


def test_operational_network_as_of_audit_and_scope():
    dsn=os.getenv("CONTROL_TEST_DSN")
    if not dsn:
        pytest.skip("CONTROL_TEST_DSN is not configured")
    from datetime import datetime, timezone, timedelta
    async def run():
        pool=await asyncpg.create_pool(dsn,min_size=1,max_size=3)
        uid=983001
        rest=["operational-ci-"+x for x in ("a","b","c","d","e")]
        token_admin="op-admin-"*7
        token_local="op-local-"*7
        token_foreign="op-other-"*7
        template=None
        at=datetime(2026,11,29,12,tzinfo=timezone.utc)
        definition={"title":"Operational CI","category":"audit","sections":[{"title":"Service","questions":[
            {"type":"yes_no_na","text":"Uniform","weight":1},
            {"type":"yes_no_na","text":"Greeting","weight":1}]}]}
        fail={"0:0":"no","0:1":"yes"}
        full={"0:0":"yes","0:1":"yes"}
        zero={"0:0":"no","0:1":"no"}
        async def report(token,cid,status=200):
            req=SimpleNamespace(app={},path="/api/control/checks/operational",
                headers={"Authorization":"Bearer "+token},json=AsyncMock(return_value={"id":cid}))
            result=await control.operational_report(req)
            assert result.status==status,(result.status,result.text)
            return json.loads(result.text).get("report")
        async def add(key,version,days,answers,score):
            time=at+timedelta(days=days)
            return await pool.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,
                due_at,completed_at,completed_by,answers,score) VALUES($1,$2,$3,$4,$4,$3,$5::jsonb,$6)
                RETURNING id""",key,version,uid,time,json.dumps(answers),score)
        try:
            for key in rest:
                await pool.execute("INSERT INTO restaurants(key,name) VALUES($1,$1)",key)
            for actor,key,superuser,token in [(uid,rest[0],True,token_admin),
                (uid+1,rest[0],False,token_local),(uid+2,rest[1],False,token_foreign)]:
                await pool.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_super_admin,permissions)
                    VALUES($1,'CI employee',$2,'УС',$3,$4,'{"control_access":true}')""",
                    actor,"operational-ci-"+str(actor),key,superuser)
                await pool.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'desktop')",
                    hashlib.sha256(token.encode()).hexdigest(),actor)
            token_hr="op-hr-"*9
            await pool.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,permissions)
                VALUES($1,'CI HR','operational-ci-hr','HR',$2,true,'{"control_access":true}')""",uid+3,rest[1])
            await pool.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'mobile')",
                hashlib.sha256(token_hr.encode()).hexdigest(),uid+3)
            template=await pool.fetchval("INSERT INTO control_templates(title,created_by) VALUES ('Operational CI',$1) RETURNING id",uid)
            v1=await pool.fetchval("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,1,$2::jsonb) RETURNING id",template,json.dumps(definition))
            v2=await pool.fetchval("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,2,$2::jsonb) RETURNING id",template,json.dumps(definition))
            await add(rest[0],v1,-8,full,100)
            await add(rest[0],v1,-4,fail,50)
            cid=await add(rest[0],v1,0,fail,50)
            await add(rest[1],v1,-3,zero,0)
            await add(rest[1],v1,-1,full,100)
            await add(rest[1],v1,1,zero,0)
            await add(rest[2],v1,-91,full,100)
            await add(rest[3],v2,-1,full,100)
            await add(rest[4],v1,-2,{},None)
            await add(rest[0],v2,-1,full,100)
            image=io.BytesIO()
            Image.new("RGB",(32,24),"orange").save(image,format="PNG")
            before=image.getvalue()
            image=io.BytesIO()
            Image.new("RGB",(32,24),"green").save(image,format="PNG")
            after=image.getvalue()
            await pool.execute("""INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content)
                VALUES($1,'0:0',$2,'image/png',$3)""",cid,uid,before)
            task=await pool.fetchval("""INSERT INTO control_tasks(check_id,question_key,description,critical,status,assignee_id,due_at)
                VALUES($1,'0:0','Uniform',true,'review',$2,$3) RETURNING id""",cid,uid+1,at)
            await pool.execute("""INSERT INTO control_task_photos(task_id,uploaded_by,content_type,content)
                VALUES($1,$2,'image/png',$3)""",task,uid+1,after)
            async def pdf(token,check,status=200,**extra):
                req=SimpleNamespace(app={},path="/api/control/checks/operational/pdf",
                    headers={"Authorization":"Bearer "+token},json=AsyncMock(return_value={"id":check,**extra}))
                response=await control.operational_report(req)
                assert response.status==status,(response.status,response.body[:200])
                assert response.headers["Cache-Control"]=="no-store"
                if status==200:
                    assert response.content_type=="application/pdf" and response.body.startswith(b"%PDF-")
                    assert "attachment" in response.headers["Content-Disposition"]
                return response
            async def native_pdf(token,check,kind="mobile",status=200):
                req=SimpleNamespace(app={},path="/api/control/checks/operational/download",
                    headers={"Origin":"https://wokkeruser.ru","Sec-Fetch-Site":"same-origin"},
                    host="wokkeruser.ru",content_type="application/x-www-form-urlencoded",
                    content_length=100,cookies={control.SESSION_COOKIE_NAMES[kind]:token},
                    post=AsyncMock(return_value={"id":str(check),"kind":kind,"session_hint":token[-16:]}))
                response=await control.operational_report(req)
                assert response.status==status,(response.status,response.body[:200])
                assert response.headers["Cache-Control"]=="no-store"
                if status==200:
                    from urllib.parse import unquote
                    assert response.content_type=="application/pdf" and response.body.startswith(b"%PDF-")
                    assert b"%%EOF" in response.body[-1024:]
                    assert "attachment" in response.headers["Content-Disposition"]
                    name=unquote(response.headers["Content-Disposition"].split("filename*=UTF-8''",1)[1])
                    assert rest[0] in name and str(check)+".pdf" in name
                return response
            incomplete=await pool.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at)
                VALUES($1,$2,$3,$4) RETURNING id""",rest[0],v1,uid,at+timedelta(hours=1))
            with patch.object(control.db,"get_pool",return_value=pool):
                request=SimpleNamespace(app={},path="/api/control/checks",headers={"Authorization":"Bearer "+token_hr},json=AsyncMock(return_value={}))
                listed=await control.list_checks(request)
                assert listed.status==200
                ids={c["id"] for c in json.loads(listed.text)["checks"]}
                assert {cid, incomplete} <= ids
                await report(token_hr,incomplete,404)
                await pdf(token_hr,incomplete,404)
                result=await report(token_admin,cid)
                net=result["network_comparison"]
                assert net["rank"]==2 and net["scored_restaurants"]==2 and net["checked_restaurants"]==3
                assert net["average_score"]==75 and net["delta_pp"]==-25
                assert net["sections"]==[{"index":0,"average_score":75,"sample_count":2}]
                assert [h["score"] for h in result["history"]]==[100,50,50]
                assert result["repeat_analysis"]["repeat_count"]==1
                assert result["violations"][0]["repeat"]["consecutive"]==2
                assert "operational-ci-b" not in json.dumps(result)
                scoped=await report(token_local,cid)
                assert scoped["network_comparison"] is None
                assert scoped["repeat_analysis"]["repeat_count"]==1
                await report(token_foreign,cid,404)
                hr=await report(token_hr,cid)
                assert hr["network_comparison"]["rank"]==2
                assert hr["violations"][0]["correction"]["status"]=="review"
                assert hr["auditor_identity"]=="hidden"
                hr_user={"user_id":uid+3,"position":"HR","is_admin":True,"restaurant_key":rest[1],"permissions":{"control_access":True},"control_client_kind":"mobile"}
                assert await control.restaurant_scope(hr_user) is None
                assert control.task_manager(hr_user)
                assert await control.completed_report_scope(hr_user) is None
                assert control.completed_report_task_view(hr_user)
                for handler,endpoint,body in [(control.check_report,"checks/report",{"id":cid}),
                    (control.report_photo,"checks/report/photo",{"id":cid,"photo_id":str(await pool.fetchval("SELECT id FROM control_check_photos WHERE check_id=$1",cid))}),
                    (control.operational_evidence_photo,"checks/operational/evidence",{"id":task,"kind":"after","photo_id":str(await pool.fetchval("SELECT id FROM control_task_photos WHERE task_id=$1",task))})]:
                    request=SimpleNamespace(app={},path="/api/control/"+endpoint,headers={"Authorization":"Bearer "+token_hr},json=AsyncMock(return_value=body))
                    assert (await handler(request)).status==200
                # Spy on renderer inputs while preserving actual PDF generation.
                from routes import control_operational_pdf
                real_renderer=control_operational_pdf.render_operational_pdf
                seen=[]
                def render(report,evidence):
                    assert all(v["correction"] is None for v in report["violations"])
                    assert "Просрочено доступных задач" not in report["management_summary"]
                    assert "Часть сведений об устранении" not in report["management_summary"]
                    seen.append(evidence)
                    return real_renderer(report,evidence)
                with patch.object(control_operational_pdf,"render_operational_pdf",side_effect=render):
                    await pdf(token_hr,cid)
                    assert set(seen[-1].values())=={before}
                    await native_pdf(token_hr,cid)
                    assert set(seen[-1].values())=={before}
                    await native_pdf(token_local,cid,kind='desktop')
                    await native_pdf(token_foreign,cid,kind='desktop',status=404)
                    await native_pdf(token_hr,cid,kind='desktop',status=403)
                    await native_pdf(token_hr,incomplete,status=404)
                    await pdf(token_admin,cid,photo_ids=[999999])
                    assert set(k[0] for k in seen[-1])=={"before"}
                    assert set(seen[-1].values())=={before}
                    await pdf(token_local,cid)
                    assert set(seen[-1].values())=={before}
                    await pool.execute("UPDATE control_tasks SET assignee_id=$2 WHERE id=$1",task,uid)
                    await pdf(token_local,cid)
                    assert list(seen[-1].values())==[before]
                    n=len(seen)
                    await pdf(token_foreign,cid,404)
                    await pdf("",cid,403)
                    assert len(seen)==n
                await pool.execute("UPDATE users SET is_admin=FALSE, permissions='{}'::jsonb WHERE user_id=$1",uid+3)
                await report(token_hr,cid,403)
                await pdf(token_hr,cid,403)
                await native_pdf(token_hr,cid,status=403)
                print("Operational PDF: scoped original evidence, native attachment, no correction evidence and unauthorized downloads verified")
                print("Operational network: 90-day cutoff, latest per site, version isolation, unscored and scoped access verified")
        finally:
            if template is not None:
                await pool.execute("DELETE FROM control_tasks WHERE check_id IN (SELECT c.id FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id WHERE v.template_id=$1)",template)
                await pool.execute("DELETE FROM control_checks WHERE version_id IN (SELECT id FROM control_template_versions WHERE template_id=$1)",template)
                await pool.execute("DELETE FROM control_template_versions WHERE template_id=$1",template)
                await pool.execute("DELETE FROM control_templates WHERE id=$1",template)
            await pool.execute("DELETE FROM users WHERE user_id=ANY($1::bigint[])",[uid,uid+1,uid+2,uid+3])
            await pool.execute("DELETE FROM restaurants WHERE key=ANY($1::text[])",rest)
            await pool.close()
    asyncio.run(run())


def test_private_auditor_receipts():
    dsn=os.getenv("CONTROL_TEST_DSN")
    if not dsn:
        pytest.skip("CONTROL_TEST_DSN is not configured")

    async def run():
        conn=await asyncpg.connect(dsn)
        tx=conn.transaction()
        await tx.start()
        class SingleConnection:
            @asynccontextmanager
            async def acquire(self):
                yield conn
        tokens={name:char*64 for name,char in [("admin","a"),("auditor","b"),("viewer","c"),("foreign","d"),("mobile","e")]}
        async def call(handler,path,actor,body,status=200,*,binary=False):
            headers={"Authorization":"Bearer "+tokens[actor]}
            if binary:
                headers.update({"X-Control-Check-Id":str(body["id"]),
                    "X-Control-Expected-Key":body["expected_key"] or "",
                    "X-Control-Receipt-Key":body["receipt_key"]})
                if "offset" in body:
                    headers.update({"X-Control-Chunk-Offset":str(body["offset"]),
                        "X-Control-Upload-Length":str(body["total"]),
                        "X-Control-Replace-Upload":"1" if body.get("replace") else "0",
                        "X-Control-Finalize-Upload":"1" if body.get("finalize") else "0"})
            req=SimpleNamespace(app={},path="/api/control/"+path,
                headers=headers,content_type="application/octet-stream" if binary else "application/json",
                json=AsyncMock(return_value=body),read=AsyncMock(return_value=body.get("receipt",b"")),
                content_length=len(body.get("receipt",b"")) if binary else None)
            result=await handler(req)
            assert result.status==status,(path,actor,result.status,result.body)
            return json.loads(result.text) if result.content_type=="application/json" else result
        try:
            await conn.execute("INSERT INTO restaurants(key,name) VALUES ('receipt-a','CI receipt A'),('receipt-b','CI receipt B')")
            await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_super_admin,permissions)
                VALUES (983001,'CI admin','receipt-ci-admin','Администратор','receipt-a',true,'{}'),
                (983002,'CI auditor','receipt-ci-auditor','Аудитор','receipt-a',false,'{"control_access":true}'),
                (983003,'CI viewer','receipt-ci-viewer','УС','receipt-a',false,'{"control_access":true,"control_receipts_view":true}'),
                (983004,'CI foreign','receipt-ci-foreign','УС','receipt-b',false,'{"control_access":true,"control_receipts_view":true}')""")
            for name,uid,kind in [("admin",983001,"desktop"),("auditor",983002,"mobile"),("viewer",983003,"desktop"),("foreign",983004,"desktop"),("mobile",983003,"mobile")]:
                await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,$3)",
                    hashlib.sha256(tokens[name].encode()).hexdigest(),uid,kind)
            image=io.BytesIO()
            Image.new("RGB",(32,64),"white").save(image,format="PNG")
            receipt=base64.b64encode(image.getvalue()).decode()
            definition={"title":"CI чек аудита","category":"audit","receipt_required":True,"sections":[{"title":"Сервис","questions":[
                {"text":"Стандарт","type":"yes_no_na","weight":1,"required":True}]}]}
            with patch.object(control.db,"get_pool",return_value=SingleConnection()):
                t=await call(control.save_template,"templates/save","admin",definition)
                # Assignment requires a mobile session, so seed the same immutable template link.
                vid=await conn.fetchval("SELECT id FROM control_template_versions WHERE template_id=$1 AND version=$2",t["id"],t["version"])
                cid=await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,due_at,assigned_by)
                    VALUES('receipt-a',$1,NOW(),983001) RETURNING id""",vid)
                answers={"0:0":{"value":"yes","comment":""}}
                saved=await call(control.check_draft,"checks/draft/save","auditor",{"id":cid,"revision":0,"draft":{"answers":answers,"comments":{},"index":0}})
                body={"id":cid,"revision":saved["revision"],"answers":answers}
                # Publishing a new version cannot relax a previously assigned audit.
                batch_questions=[
                    {"text":"Обычная задача","type":"yes_no_na","weight":1,"required":True,"create_task":True},
                    {"text":"Критическая задача","type":"yes_no_na","weight":1,"required":True,"critical":True},
                    {"text":"Ещё одна задача","type":"yes_no_na","weight":1,"required":True,"create_task":True},
                    {"text":"Без задачи","type":"yes_no_na","weight":1,"required":True},
                ]
                v2=await call(control.save_template,"templates/save","admin",dict(definition,id=t["id"],version=t["version"],receipt_required=False,
                    sections=[{"title":"Сервис","questions":batch_questions}]))
                vid2=await conn.fetchval("SELECT id FROM control_template_versions WHERE template_id=$1 AND version=$2",v2["id"],v2["version"])
                cid2=await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,due_at,assigned_by)
                    VALUES('receipt-a',$1,NOW(),983001) RETURNING id""",vid2)
                batch_answers={f"0:{i}":{"value":"no","comment":""} for i in range(len(batch_questions))}
                saved2=await call(control.check_draft,"checks/draft/save","auditor",{"id":cid2,"revision":0,"draft":{"answers":batch_answers,"comments":{},"index":0}})
                completed2=await call(control.complete_check,"checks/complete","auditor",{"id":cid2,"revision":saved2["revision"],"answers":batch_answers})
                assert completed2=={"score":0,"violations":4}
                tasks2=await conn.fetch("SELECT id,question_key,description,critical FROM control_tasks WHERE check_id=$1 AND report_active ORDER BY question_key",cid2)
                assert [(r["question_key"],r["description"],r["critical"]) for r in tasks2]==[
                    ("0:0","Обычная задача",False),("0:1","Критическая задача",True),("0:2","Ещё одна задача",False)]
                await call(control.manage_report_change,"reports/manage/change","admin",{"id":cid2,"revision":0,"action":"rework","reason":"Проверить задачи"})
                reopened=await call(control.check_draft,"checks/draft","auditor",{"id":cid2})
                corrected=dict(batch_answers,**{"0:0":{"value":"yes","comment":""}})
                changed2=await call(control.check_draft,"checks/draft/save","auditor",{"id":cid2,"revision":reopened["revision"],"draft":{"answers":corrected,"comments":{},"index":0}})
                await call(control.complete_check,"checks/complete","auditor",{"id":cid2,"revision":changed2["revision"],"answers":corrected})
                active2=await conn.fetch("SELECT id,question_key FROM control_tasks WHERE check_id=$1 AND report_active ORDER BY question_key",cid2)
                assert [(r["id"],r["question_key"]) for r in active2]==[(r["id"],r["question_key"]) for r in tasks2[1:]]
                assert await conn.fetchval("SELECT count(*) FROM control_tasks WHERE check_id=$1",cid2)==3
                assert await conn.fetchval("SELECT count(*) FROM control_check_receipts WHERE check_id=$1",cid2)==0
                assert (await call(control.complete_check,"checks/complete","auditor",body,400))["error"]=="receipt_required"
                assert (await call(control.complete_check,"checks/complete","auditor",dict(body,receipt="bad"),400))["error"]=="invalid_receipt"
                assert await conn.fetchval("SELECT completed_at FROM control_checks WHERE id=$1",cid) is None
                assert await conn.fetchval("SELECT count(*) FROM control_check_receipts WHERE check_id=$1",cid)==0
                stage={"id":cid,"expected_key":None,"receipt_key":"a"*32,"receipt":receipt}
                await call(control.draft_receipt,"checks/draft/receipt","admin",stage,403)
                await call(control.draft_receipt,"checks/draft/receipt","foreign",stage,403)
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(stage,id=cid2),409)
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(stage,receipt="bad"),400)
                assert (await call(control.draft_receipt,"checks/draft/receipt","auditor",stage))["receipt_key"]=="a"*32
                staged=await conn.fetchrow("SELECT content,updated_at FROM control_draft_receipts WHERE check_id=$1 AND user_id=983002",cid)
                raw_stage=dict(stage,receipt=image.getvalue())
                assert (await call(control.draft_receipt,"checks/draft/receipt","auditor",raw_stage,binary=True))["receipt_key"]=="a"*32
                assert await conn.fetchrow("SELECT content,updated_at FROM control_draft_receipts WHERE check_id=$1 AND user_id=983002",cid)==staged
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(raw_stage,receipt_key="b"*32),409,binary=True)
                await call(control.draft_receipt,"checks/draft/receipt","foreign",raw_stage,403,binary=True)
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(raw_stage,receipt=b"bad"),400,binary=True)
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(stage,receipt_key="b"*32),409)
                assert (await call(control.check_draft,"checks/draft","auditor",{"id":cid}))["receipt_key"]=="a"*32
                assert "receipt_key" not in await call(control.check_draft,"checks/draft","mobile",{"id":cid})
                assert (await call(control.list_receipts,"receipts","admin",{}))["receipts"]==[]
                await call(control.receipt_file,"receipts/file","admin",{"id":str(cid)},404)
                await call(control.complete_check,"checks/complete","auditor",dict(body,receipt_key="b"*32),409)
                assert (await call(control.draft_receipt,"checks/draft/receipt","auditor",{"id":cid,"expected_key":"a"*32,"receipt_key":None}))["receipt_key"] is None
                await call(control.complete_check,"checks/complete","auditor",dict(body,receipt_key="a"*32),409)
                # A non-compressible PNG exceeds the transport chunk size.
                large=io.BytesIO()
                Image.frombytes("RGB",(512,512),hashlib.shake_256(b"receipt-fixture").digest(512*512*3)).save(large,format="PNG")
                raw=large.getvalue()
                limit=control.RECEIPT_CHUNK_BYTES
                assert limit<len(raw)<2*limit
                first={"id":cid,"expected_key":None,"receipt_key":"c"*32,"offset":0,"total":len(raw),"receipt":raw[:limit],"replace":True}
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(first,finalize=True),400,binary=True)
                final={"id":cid,"expected_key":None,"receipt_key":"c"*32,"upload_length":len(raw)}
                await call(control.draft_receipt,"checks/draft/receipt","foreign",first,403,binary=True)
                assert (await call(control.draft_receipt,"checks/draft/receipt","auditor",first,binary=True))["offset"]==limit
                assert (await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(first,replace=False),binary=True))["offset"]==limit
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(first,receipt=b"x"*limit),409,binary=True)
                await call(control.draft_receipt,"checks/draft/receipt","auditor",dict(first,receipt_key="d"*32,replace=False),409,binary=True)
                await call(control.draft_receipt,"checks/draft/receipt","auditor",final,409)
                assert await conn.fetchval("SELECT count(*) FROM control_draft_receipts WHERE check_id=$1",cid)==0
                assert "receipt_key" not in await call(control.check_draft,"checks/draft","mobile",{"id":cid})
                await call(control.receipt_file,"receipts/file","admin",{"id":str(cid)},404)
                second=dict(first,offset=limit,receipt=raw[limit:],replace=False)
                second["finalize"]=True
                ack={"offset":len(raw),"receipt_key":"c"*32}
                assert await call(control.draft_receipt,"checks/draft/receipt","auditor",second,binary=True)==ack
                assert await call(control.draft_receipt,"checks/draft/receipt","auditor",second,binary=True)==ack
                assert (await call(control.draft_receipt,"checks/draft/receipt","auditor",final))["receipt_key"]=="c"*32
                assert (await call(control.draft_receipt,"checks/draft/receipt","auditor",final))["receipt_key"]=="c"*32
                assert await conn.fetchval("SELECT count(*) FROM control_receipt_uploads WHERE check_id=$1",cid)==0
                stored=await conn.fetchval("SELECT content FROM control_draft_receipts WHERE check_id=$1 AND user_id=983002",cid)
                with Image.open(io.BytesIO(stored)) as actual, Image.open(io.BytesIO(raw)) as original:
                    assert actual.size==original.size and actual.tobytes()==original.tobytes()
                await call(control.complete_check,"checks/complete","auditor",dict(body,receipt_key="c"*32))
                assert await conn.fetchval("SELECT count(*) FROM control_draft_receipts WHERE check_id=$1",cid)==0
                assert await conn.fetchval("SELECT count(*) FROM control_check_receipts WHERE check_id=$1",cid)==1
                await call(control.draft_receipt,"checks/draft/receipt","auditor",stage,409)
                assert await conn.fetchval("SELECT count(*) FROM control_check_photos WHERE check_id=$1",cid)==0
                assert await conn.fetchval("SELECT permissions FROM users WHERE user_id=983001") in ("{}",{})
                assert (await call(control.list_receipts,"receipts","admin",{}))["receipts"][0]["id"]==str(cid)
                assert (await call(control.receipt_file,"receipts/file","admin",{"id":str(cid)})).content_type=="image/png"
                await call(control.receipt_file,"receipts/file","auditor",{"id":str(cid)},403)
                await call(control.receipt_file,"receipts/file","mobile",{"id":str(cid)},403)
                await call(control.receipt_file,"receipts/file","foreign",{"id":str(cid)},404)
                assert (await call(control.list_receipts,"receipts","foreign",{}))["receipts"]==[]
                items=(await call(control.list_receipts,"receipts","viewer",{}))["receipts"]
                assert len(items)==1 and items[0]["id"]==str(cid) and items[0]["restaurant_name"]=="CI receipt A"
                assert items[0]["title"]=="CI чек аудита" and "content" not in items[0]
                assert items[0]["auditor_name"]=="CI auditor"
                await conn.execute("INSERT INTO control_guest_identity_history(user_id,full_name,login) VALUES($1,$2,$3) ON CONFLICT DO NOTHING",983002,"CI auditor","receipt-ci-auditor")
                assert (await call(control.list_receipts,"receipts","viewer",{}))["receipts"][0]["auditor_name"]=="Тайный гость"
                assert (await call(control.list_receipts,"receipts","admin",{}))["receipts"][0]["auditor_name"]=="CI auditor"
                await conn.execute("DELETE FROM control_guest_identity_history WHERE user_id=$1",983002)
                assert (await call(control.receipt_file,"receipts/file","viewer",{"id":str(cid)})).content_type=="image/png"
                report=(await call(control.check_report,"checks/report","admin",{"id":cid}))["report"]
                assert report["sections"][0]["items"][0]["photo_ids"]==[]
                original_receipt=await conn.fetchval("SELECT content FROM control_check_receipts WHERE check_id=$1",cid)
                await call(control.manage_report_change,"reports/manage/change","viewer",{"id":cid,"revision":0,"action":"rework","reason":"Нет полномочий"},403)
                returned=await call(control.manage_report_change,"reports/manage/change","admin",{"id":cid,"revision":0,"action":"rework","reason":"Исправить ответ"})
                assert returned["state"]=="rework"
                await call(control.receipt_file,"receipts/file","admin",{"id":str(cid)},404)
                returned_draft=await call(control.check_draft,"checks/draft","auditor",{"id":cid})
                assert returned_draft["retained_receipt"] is True and returned_draft["draft"]["answers"]==answers
                await call(control.complete_check,"checks/complete","auditor",{"id":cid,"revision":returned_draft["revision"],"answers":answers})
                assert await conn.fetchval("SELECT content FROM control_check_receipts WHERE check_id=$1",cid)==original_receipt
                assert (await call(control.receipt_file,"receipts/file","admin",{"id":str(cid)})).content_type=="image/png"
                await conn.execute("UPDATE restaurants SET force_status='closed' WHERE key='receipt-a'")
                assert (await call(control.list_receipts,"receipts","admin",{}))["receipts"]==[]
                await call(control.receipt_file,"receipts/file","admin",{"id":str(cid)},404)
                assert (await call(control.list_receipts,"receipts","viewer",{}))["receipts"]==[]
                await call(control.receipt_file,"receipts/file","viewer",{"id":str(cid)},404)
                await conn.execute("UPDATE restaurants SET force_status='open',name='Офис' WHERE key='receipt-a'")
                assert (await call(control.list_receipts,"receipts","viewer",{}))["receipts"]==[]
                await call(control.receipt_file,"receipts/file","viewer",{"id":str(cid)},404)
                await conn.execute("UPDATE restaurants SET name='CI receipt A' WHERE key='receipt-a'")
                assert len((await call(control.list_receipts,"receipts","viewer",{}))["receipts"])==1
                await conn.execute("UPDATE users SET permissions=permissions-'control_receipts_view' WHERE user_id=983003")
                await call(control.receipt_file,"receipts/file","viewer",{"id":str(cid)},403)
                item=(await call(control.list_receipts,"receipts","admin",{}))["receipts"][0]
                deletion={"id":str(cid),"created_at":item["created_at"]}
                await call(control.delete_receipt,"receipts/delete","viewer",deletion,403)
                await call(control.delete_receipt,"receipts/delete","mobile",deletion,403)
                await call(control.delete_receipt,"receipts/delete","foreign",deletion,403)
                await call(control.delete_receipt,"receipts/delete","admin",dict(deletion,created_at="2000-01-01T00:00:00Z"),409)
                await call(control.delete_receipt,"receipts/delete","admin",deletion)
                await call(control.delete_receipt,"receipts/delete","admin",deletion,409)
                assert (await call(control.list_receipts,"receipts","admin",{}))["receipts"]==[]
                await call(control.receipt_file,"receipts/file","admin",{"id":str(cid)},404)
                assert await conn.fetchval("SELECT completed_at IS NOT NULL FROM control_checks WHERE id=$1",cid)
                assert await conn.fetchval("SELECT count(*) FROM control_receipt_deletions WHERE check_id=$1 AND actor_id=983001",cid)==1
                assert (await call(control.check_report,"checks/report","admin",{"id":cid}))["report"]

        finally:
            await tx.rollback()
            await conn.close()
    asyncio.run(run())


def test_portal_mobile_owner_runs_control_without_legacy_password(monkeypatch):
    """Actual aiohttp routes plus disposable PostgreSQL; no working user or restaurant."""
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import portal_control_mobile as bridge, portal_launch, portal_pilot, portal_session
    from routes.portal_original import retire_pilot_documents
    from app import security_headers_middleware
    import re

    dsn = os.getenv("CONTROL_TEST_DSN")
    if not dsn:
        pytest.skip("CONTROL_TEST_DSN is not configured")
    monkeypatch.setenv("WOKKER_PORTAL_PILOT", "1")
    monkeypatch.setenv("WOKKER_PORTAL_PRIMARY", "1")
    monkeypatch.setenv("WOKKER_PORTAL_SESSION_SECRET", "8f" * 32)

    async def run():
        conn = await asyncpg.connect(dsn)
        # The existing PDF renderer requires a repeatable-read snapshot.
        tx = conn.transaction(isolation="repeatable_read")
        await tx.start()
        uid = 981897
        cookie = "m." + "Q" * 43
        key = portal_session._session_db_key(cookie, portal_session._portal_secret())

        class SingleConnection:
            @asynccontextmanager
            async def acquire(self):
                yield conn

        async def session_db_call(fn, *args):
            if fn is portal_session._sync_get_session_user:
                return await conn.fetchval("SELECT user_id FROM web_sessions WHERE token=$1", args[0])
            if fn is portal_session._sync_get_user:
                row = await conn.fetchrow("SELECT * FROM users WHERE user_id=$1", args[0])
                return dict(row) if row else None
            if fn is portal_session._sync_delete_session:
                await conn.execute("DELETE FROM web_sessions WHERE token=$1", args[0])
                return
            raise AssertionError(fn)

        headers = {"Host": portal_session.PORTAL_HOST, "Origin": portal_session.PORTAL_ORIGIN,
                   "Sec-Fetch-Site": "same-origin"}
        session_cookie = f"{portal_session.PORTAL_COOKIE_NAME}={cookie}"

        try:
            await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_super_admin,permissions)
                VALUES($1,'CI portal owner','ci-portal-owner-control','Администратор',NULL,TRUE,'{}')""", uid)
            await conn.execute("""INSERT INTO restaurants(key,name,force_status)
                 VALUES ('portal-control-live-test','CI portal Control','open'),
                        ('portal-control-closed-test','CI closed Control','closed')""")
            await conn.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES($1,$2,NOW())",key,uid)
            await conn.execute("""INSERT INTO users(user_id,full_name,login,position,is_super_admin)
                VALUES($1,'CI portal owner','ci-portal-owner-control-other','Администратор',TRUE)""",uid+1)
            other_cookie = "m." + "S" * 43
            await conn.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES($1,$2,NOW())",
                               portal_session._session_db_key(other_cookie,portal_session._portal_secret()),uid+1)
            token = "R" * 64
            await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'desktop')",
                               hashlib.sha256(token.encode()).hexdigest(),uid)
            with patch.object(control.db,"get_pool",return_value=SingleConnection()):
                definition = {"title":"CI обычная проверка","category":"audit","sections":[{"title":"Стандарты","questions":[
                    {"text":"Рабочая зона","type":"yes_no_na","weight":5,"required":True}]}]}
                req = SimpleNamespace(app={}, path="/api/control/templates/save",
                    headers={"Authorization":"Bearer "+token}, json=AsyncMock(return_value=definition))
                template = await control.save_template(req)
                assert template.status == 200, template.body
                t = json.loads(template.text)
                app = web.Application(middlewares=[security_headers_middleware,portal_launch.browser_portal_gate,retire_pilot_documents])
                app.router.add_post("/api/portal/launch",portal_launch.launch_module)
                assert portal_pilot.register_portal_pilot(app)
                app.add_routes(control.routes)
                monkeypatch.setattr(portal_session,"_run",session_db_call)
                async with TestClient(TestServer(app)) as client:
                    portal = {**headers,"Cookie":session_cookie}
                    home = await client.get("/api/portal/mobile/workspace",headers=portal)
                    assert (await home.json())["control_mobile"] == bridge.PATH
                    start = await client.post("/api/portal/launch",data={"destination":bridge.PATH},
                                              headers={**portal,"Sec-Fetch-Mode":"navigate"},allow_redirects=False)
                    assert start.status == 303 and start.headers["Location"] == bridge.PATH
                    launch_cookie = start.cookies[portal_launch._COOKIE].value
                    page = await client.get(bridge.PATH,headers={
                        **portal,"Cookie":session_cookie + f"; {portal_launch._COOKIE}={launch_cookie}"
                    },allow_redirects=False)
                    assert page.status == 200 and "no-store" in page.headers["Cache-Control"]
                    directives=dict(part.strip().split(maxsplit=1) for part in page.headers["Content-Security-Policy"].split(";") if part.strip())
                    assert directives["default-src"]=="'none'" and directives["script-src"]=="'self'"
                    assert "blob:" in directives["img-src"].split() and all("blob:" not in v for k,v in directives.items() if k!="img-src")
                    assert page.cookies[bridge.COOKIE]["httponly"] and page.cookies[bridge.COOKIE]["secure"]
                    assert page.cookies[bridge.COOKIE]["path"] == "/api/control"
                    doc = await page.text()
                    assert 'type="password"' not in doc and 'href="/mobile"' in doc and 'href="/admin"' not in doc
                    nonce = re.search(r'data-portal-control-context="([a-f0-9]{32})"',doc)[1]
                    linked = session_cookie + f"; {bridge.COOKIE}={page.cookies[bridge.COOKIE].value}"
                    proof = {**headers,"Cookie":linked,"X-Wokker-Portal":bridge.API_HEADER,
                             bridge.CONTEXT_HEADER:nonce}
                    async def call(path, body, status=200):
                        r = await client.post("/api/control/"+path,headers=proof,json=body)
                        assert r.status==status,(path,r.status,await r.text())
                        return await r.json()
                    # A second owner with the same display name is still a different actor.
                    other_proof = {**proof,"Cookie":linked.replace(cookie,other_cookie,1)}
                    assert (await client.post("/api/control/me",headers=other_proof,json={})).status == 403
                    profile = await call("me",{})
                    assert profile["full_name"]=="CI portal owner"
                    assert profile["client_kind"]=="mobile" and profile["can_self_start"] is True
                    assert not profile["template_editor"] and not profile["can_manage_reports"]
                    catalog = await call("checks/self-catalog",{})
                    assert "portal-control-live-test" in {r["key"] for r in catalog["restaurants"]}
                    assert "portal-control-closed-test" not in {r["key"] for r in catalog["restaurants"]}
                    payload = {"restaurant_key":"portal-control-live-test","template_id":t["id"],"version":t["version"]}
                    await call("checks/self-start",dict(payload,restaurant_key="portal-control-closed-test"),404)
                    started = await call("checks/self-start",payload,201)
                    cid = started["check"]["id"]
                    assert await conn.fetchval("SELECT self_started_by FROM control_checks WHERE id=$1",cid)==uid
                    assert (await call("checks/self-start",payload))["check"]["id"]==cid
                    # The portal bridge has not created any legacy bearer sessions.
                    assert await conn.fetchval("SELECT count(*) FROM control_sessions WHERE user_id=$1",uid)==1
                    await conn.execute("UPDATE users SET is_super_admin=FALSE,position='Сотрудник',permissions='{}' WHERE user_id=$1",uid)
                    await call("me",{},403)
                    await call("checks/draft",{"id":cid},403)
                    await conn.execute("UPDATE users SET is_super_admin=TRUE,position='Администратор' WHERE user_id=$1",uid)
                    draft = await call("checks/draft/save",{"id":cid,"revision":0,
                        "draft":{"answers":{"0:0":{"value":"yes","comment":""}},"comments":{},"index":0}})
                    image = io.BytesIO()
                    Image.new("RGB",(640,320),"white").save(image,format="PNG")
                    photo = await client.post("/api/control/checks/photo",headers={
                        **proof,"Content-Type":"application/octet-stream","X-Control-Check-Id":str(cid),
                        "X-Control-Revision":str(draft["revision"]),"X-Control-Gallery-Slot":"0",
                        "X-Control-Question-Key":"0:0","X-Control-Request-Id":"a"*32,
                    },data=image.getvalue())
                    assert photo.status == 200, await photo.text()
                    saved = await photo.json()
                    thumb = await client.post("/api/control/checks/draft/photo",headers=proof,
                                              json={"id":cid,"photo_id":str(saved["id"]),"thumbnail":True})
                    assert thumb.status == 200 and thumb.content_type in ("image/jpeg","image/png")
                    await call("checks/complete",{"id":cid,"revision":saved["revision"],"answers":{"0:0":{"value":"yes","comment":""}}})
                    pdf = await client.post("/api/control/checks/operational/download",
                        headers={**headers,"Cookie":linked},
                        data={"id":str(cid),"kind":bridge.API_HEADER,"session_hint":nonce})
                    assert pdf.status==200 and pdf.content_type=="application/pdf" and (await pdf.read()).startswith(b"%PDF-")
                    assert "attachment" in pdf.headers["Content-Disposition"]
                    assert (await client.get("/mobile",headers=portal)).status==200
                    assert (await client.post("/api/portal/logout",headers=portal,json={})).status==200
                    await call("me",{},403)
                    await call("checks/self-start",payload,403)
                    # The existing role-update trigger revokes even the original desktop fixture.
                    assert await conn.fetchval("SELECT count(*) FROM control_sessions WHERE user_id=$1",uid)==0
        finally:
            await tx.rollback()
            await conn.close()

    asyncio.run(run())


def test_portal_mobile_limited_roles_run_ordinary_audits_without_foreign_access(monkeypatch):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from routes import portal_control_mobile as bridge, portal_launch, portal_pilot, portal_session
    from routes.portal_original import retire_pilot_documents
    import re
    dsn = os.getenv("CONTROL_TEST_DSN")
    if not dsn:
        pytest.skip("CONTROL_TEST_DSN is not configured")
    for key, value in {"WOKKER_PORTAL_PILOT":"1", "WOKKER_PORTAL_PRIMARY":"1",
                       "WOKKER_PORTAL_SESSION_SECRET":"8f"*32}.items():
        monkeypatch.setenv(key, value)

    async def run():
        conn = await asyncpg.connect(dsn)
        tx = conn.transaction(isolation="repeatable_read")
        await tx.start()
        root = 981741
        roles = [(root+1,"Территориальный управляющий",False,{},False),
                 (root+2,"Специалист по стандартам",True,{},True),
                 (root+3,"HR",False,{},True),
                 (root+4,"Руководитель проекта",False,{},True),
                 (root+5,"Администратор",True,{"admin_access":True,"control_access":True},False)]
        class SingleConnection:
            @asynccontextmanager
            async def acquire(self):
                yield conn
        async def session_db_call(fn, *args):
            if fn is portal_session._sync_get_session_user:
                return await conn.fetchval("SELECT user_id FROM web_sessions WHERE token=$1",args[0])
            if fn is portal_session._sync_get_user:
                row=await conn.fetchrow("SELECT * FROM users WHERE user_id=$1",args[0])
                return dict(row) if row else None
            if fn is portal_session._sync_delete_session:
                await conn.execute("DELETE FROM web_sessions WHERE token=$1",args[0])
                return
            raise AssertionError(fn)
        headers={"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,"Sec-Fetch-Site":"same-origin"}
        try:
            await conn.execute("INSERT INTO users(user_id,full_name,login,position,is_super_admin) VALUES($1,'CI owner','ci-audit-owner','Администратор',TRUE)",root)
            for uid, title, flag, perms, _ in roles:
                await conn.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,permissions)
                    VALUES($1,'CI executor',$2,$3,$4,$5::jsonb)""",uid,"ci-audit-role-"+str(uid),title,flag,json.dumps(perms))
            await conn.execute("""INSERT INTO restaurants(key,name,force_status,territory_manager_id) VALUES
                ('audit-role-a','CI A','open',$1),('audit-role-b','CI B','open',$2),
                ('audit-role-closed','CI closed','temporary_closed',$1)""",root+1,root)
            await conn.execute("UPDATE users SET restaurant_key='audit-role-a' WHERE user_id BETWEEN $1 AND $2",root+1,root+5)
            token="N"*64
            await conn.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES($1,$2,'desktop')",
                               hashlib.sha256(token.encode()).hexdigest(), root)
            with patch.object(control.db,"get_pool",return_value=SingleConnection()):
                definitions=[]
                for category in ("audit","checklist","mystery_guest"):
                    definition={"title":"CI role "+category,"category":category,"sections":[{"title":"Test","questions":[
                        {"text":"Рабочая зона","type":"yes_no_na","weight":5,"required":True}]}]}
                    req=SimpleNamespace(app={},path="/api/control/templates/save",
                        headers={"Authorization":"Bearer "+token},json=AsyncMock(return_value=definition))
                    result=await control.save_template(req)
                    assert result.status==200,result.body
                    definitions.append(json.loads(result.text))
                ordinary, checklist, guest = definitions
                app=web.Application(middlewares=[portal_launch.browser_portal_gate,retire_pilot_documents])
                app.router.add_post("/api/portal/launch",portal_launch.launch_module)
                assert portal_pilot.register_portal_pilot(app)
                app.add_routes(control.routes)
                monkeypatch.setattr(portal_session,"_run",session_db_call)
                async with TestClient(TestServer(app)) as client:
                    async def enter(uid, idx):
                        cookie="m."+chr(65+idx)*43
                        key=portal_session._session_db_key(cookie,portal_session._portal_secret())
                        await conn.execute("INSERT INTO web_sessions(token,user_id,last_used_at) VALUES($1,$2,NOW())",key,uid)
                        base=f"{portal_session.PORTAL_COOKIE_NAME}={cookie}"
                        portal={**headers,"Cookie":base}
                        work=await client.get("/api/portal/mobile/workspace",headers=portal)
                        assert (await work.json())["control_mobile"]==bridge.PATH
                        launch=await client.post("/api/portal/launch",data={"destination":bridge.PATH},
                            headers=portal,allow_redirects=False)
                        assert launch.headers["Location"]==bridge.PATH
                        ticket=launch.cookies[portal_launch._COOKIE].value
                        page=await client.get(bridge.PATH,headers={**portal,"Cookie":base+f"; {portal_launch._COOKIE}={ticket}"},
                            allow_redirects=False)
                        assert page.status==200
                        doc=await page.text()
                        assert "data-portal-control-audit-only" in doc
                        nonce=re.search(r'data-portal-control-context="([a-f0-9]{32})"',doc)[1]
                        return {**headers,"Cookie":base+f"; {bridge.COOKIE}={page.cookies[bridge.COOKIE].value}",
                                "X-Wokker-Portal":bridge.API_HEADER,bridge.CONTEXT_HEADER:nonce}
                    async def call(proof,path,body,status=200):
                        r=await client.post("/api/control/"+path,headers=proof,json=body)
                        assert r.status==status,(path,r.status,await r.text())
                        return await r.json()
                    foreign_id=None
                    for idx,(uid,title,flag,perms,network) in enumerate(roles):
                        proof=await enter(uid,idx)
                        profile=await call(proof,"me",{})
                        assert profile["can_self_start"] and not profile["can_assign"] and not profile["template_editor"]
                        catalog=await call(proof,"checks/self-catalog",{})
                        points={r["key"] for r in catalog["restaurants"]}
                        assert "audit-role-a" in points and ("audit-role-b" in points)==network
                        assert "audit-role-closed" not in points
                        templates={r["id"] for r in catalog["templates"]}
                        assert ordinary["id"] in templates and checklist["id"] in templates and guest["id"] not in templates
                        payload={"restaurant_key":"audit-role-a","template_id":ordinary["id"],"version":ordinary["version"]}
                        await call(proof,"checks/self-start",dict(payload,restaurant_key="audit-role-closed"),404)
                        if not network: await call(proof,"checks/self-start",dict(payload,restaurant_key="audit-role-b"),404)
                        await call(proof,"checks/self-start",dict(payload,template_id=guest["id"],version=guest["version"]),404)
                        await call(proof,"checks/assign",{},403)
                        await call(proof,"guests",{},403)
                        started=await call(proof,"checks/self-start",payload,201)
                        cid=started["check"]["id"]
                        assert (await call(proof,"checks/self-start",payload))["check"]["id"]==cid
                        listed=await call(proof,"checks",{})
                        assert cid in {r["id"] for r in listed["checks"]}
                        if foreign_id:
                            assert foreign_id not in {r["id"] for r in listed["checks"]}
                            await call(proof,"checks/draft",{"id":foreign_id},404)
                            await call(proof,"checks/report",{"id":foreign_id},404)
                            await call(proof,"checks/complete",{"id":foreign_id,"revision":0,"answers":{}},404)
                        # Territory access is rechecked even with the original signed grant.
                        if idx==0:
                            await conn.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key='audit-role-a'",root)
                            await call(proof,"checks/draft",{"id":cid},404)
                            await call(proof,"checks/self-start",payload,404)
                            await conn.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key='audit-role-a'",uid)
                        answers={"0:0":{"value":"yes","comment":""}}
                        saved=await call(proof,"checks/draft/save",{"id":cid,"revision":0,
                            "draft":{"answers":answers,"comments":{},"index":0}})
                        if idx==1:
                            image=io.BytesIO()
                            Image.new("RGB",(640,320),"white").save(image,format="PNG")
                            photo=await client.post("/api/control/checks/photo",headers={**proof,
                                "Content-Type":"application/octet-stream","X-Control-Check-Id":str(cid),
                                "X-Control-Revision":str(saved["revision"]),"X-Control-Gallery-Slot":"0",
                                "X-Control-Question-Key":"0:0","X-Control-Request-Id":"b"*32},data=image.getvalue())
                            assert photo.status==200,await photo.text()
                            saved=await photo.json()
                            thumbnail=await client.post("/api/control/checks/draft/photo",headers=proof,
                                json={"id":cid,"photo_id":str(saved["id"]),"thumbnail":True})
                            assert thumbnail.status==200
                        await call(proof,"checks/complete",{"id":cid,"revision":saved["revision"],"answers":answers})
                        assert (await call(proof,"checks/report",{"id":cid}))["report"]["id"]==cid
                        assert await conn.fetchval("SELECT completed_by FROM control_checks WHERE id=$1",cid)==uid
                        if idx==1:
                            pdf=await client.post("/api/control/checks/operational/download",
                                headers={**headers,"Cookie":proof["Cookie"]},data={"id":str(cid),"kind":bridge.API_HEADER,
                                    "session_hint":proof[bridge.CONTEXT_HEADER]})
                            assert pdf.status==200 and (await pdf.read()).startswith(b"%PDF-")
                        foreign_id=cid
                        await conn.execute("UPDATE users SET position='Сотрудник',is_admin=FALSE,permissions='{}' WHERE user_id=$1",uid)
                        await call(proof,"me",{},403)
                        await call(proof,"checks/self-start",payload,403)
                        await conn.execute("UPDATE users SET position=$2,is_admin=$3,permissions=$4::jsonb WHERE user_id=$1",
                                           uid,title,flag,json.dumps(perms))
                    assert await conn.fetchval("SELECT count(*) FROM control_sessions WHERE user_id BETWEEN $1 AND $2",root+1,root+5)==0
        finally:
            await tx.rollback()
            await conn.close()
    asyncio.run(run())
