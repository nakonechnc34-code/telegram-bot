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
            Image.new("RGB",(16,16),"white").save(image,format="PNG")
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
                p = await call(control.upload_check_photo,"checks/photo",tokens["worker"],
                               {"id":cid,"revision":1,"question_key":"0:0","photo":photo})
                assert p["revision"] == 2
                await call(control.complete_check,"checks/complete",tokens["worker"],{"id":cid,"revision":1,"answers":answers},409)
                result = await call(control.complete_check,"checks/complete",tokens["worker"],{"id":cid,"revision":2,"answers":answers})
                assert result == {"score":0,"violations":1}
                await call(control.complete_check,"checks/complete",tokens["worker"],{"id":cid,"revision":2,"answers":answers},409)
                await call(control.check_draft,"checks/draft/save",tokens["worker"],payload,409)
                await call(control.check_report,"checks/report",tokens["foreign"],{"id":cid},404)
                report = (await call(control.check_report,"checks/report",tokens["admin"],{"id":cid}))["report"]
                assert report["score"] == 0 and report["summary"]["failed"] == 1
                pid = report["sections"][0]["items"][0]["photo_id"]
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
                await call(control.task_evidence,"tasks/evidence",tokens["foreign"],{"id":tid},404)
                await call(control.task_evidence,"tasks/evidence",tokens["guest"],{"id":tid},403)
                assert await conn.fetchval("SELECT status FROM control_tasks WHERE id=$1",tid) == "closed"
                assert await conn.fetchval("SELECT draft_payload IS NULL FROM control_checks WHERE id=$1",cid)
                assert await conn.fetchval("SELECT count(*) FROM control_check_drafts WHERE check_id=$1",cid)==0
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

        finally:
            await tx.rollback()
            await conn.close()
    asyncio.run(run())
