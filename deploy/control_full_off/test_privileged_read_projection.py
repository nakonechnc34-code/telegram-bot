"""GitHub-only privileged original CONTROL read projection role, all old read families."""
import asyncio,datetime,io,json,os,tempfile
from pathlib import Path
from urllib.parse import urlencode
import asyncpg
from aiohttp import ClientSession,UnixConnector,web
from PIL import Image
from deploy.control_full_off import native_authority as a,private_control_sidecar as w
from deploy.control_full_off.test_native_migrated_postgres import DSN,OWNER,TU,OTHER,GUEST,A,B,C,setup
READER="postgresql://wokker_control_full_privileged_reader:fixture-ci-only@127.0.0.1:5432/postgres"
SCHEMA="control_full_privileged_read"
async def fixture(conn):
    own,foreign,same_other,photo,raw=await setup(conn)
    task=await conn.fetchval("""INSERT INTO control_tasks(check_id,question_key,description,assignee_id,due_at) VALUES($1,'0:0','CI task',$2,now()) RETURNING id""",own,OWNER)
    await conn.execute("INSERT INTO control_task_history(task_id,actor_id,action,details) VALUES($1,$2,'assigned','{}')",task,OWNER)
    taskphoto=await conn.fetchval("INSERT INTO control_task_photos(task_id,uploaded_by,content_type,content) VALUES($1,$2,'image/png',$3) RETURNING id",task,OWNER,raw)
    equip=await conn.fetchval("INSERT INTO control_equipment(restaurant_key,name,kind,unit,lower_limit,upper_limit,created_by) VALUES($1,'CI device','temperature','C',0,5,$2) RETURNING id",A,OWNER)
    await conn.execute("INSERT INTO control_readings(equipment_id,value,lower_limit,upper_limit,deviation,recorded_by) VALUES($1,3,0,5,FALSE,$2)",equip,OWNER)
    did=await conn.fetchval("INSERT INTO control_documents(category,restaurant_key,created_by) VALUES('standards',$1,$2) RETURNING id",A,OWNER)
    doc=await conn.fetchval("INSERT INTO control_document_versions(document_id,version,title,content,published_by) VALUES($1,1,'CI doc','CI content',$2) RETURNING id",did,OWNER)
    vid=await conn.fetchval("SELECT version_id FROM control_checks WHERE id=$1",own)
    await conn.execute("INSERT INTO control_schedules(restaurant_key,version_id,created_by,frequency,next_due,anchor_day) VALUES($1,$2,$3,'daily',now(),1)",A,vid,OWNER)
    await conn.execute("INSERT INTO control_check_receipts(check_id,content_type,content) VALUES($1,'image/png',$2)",own,raw)
    ver=await conn.fetchval("""INSERT INTO control_report_versions(check_id,revision,actor_id,action,reason,before_state,after_state,before_answers,after_answers,before_score,after_score) VALUES($1,1,$2,'edit','CI correction','active','active','{}','{}',100,100) RETURNING id""",own,OWNER)
    await conn.execute("""INSERT INTO control_report_version_photos(version_id,photo_id,question_key,gallery_slot,uploaded_by,content_type,content,created_at)
      VALUES($1,$2,'0:0',0,$3,'image/png',$4,now())""",ver,photo,OWNER,raw)
    await conn.execute("INSERT INTO control_email_outbox(check_id,report_revision,recipient,resubmitted,status,attempts,sent_at) VALUES($1,1,'fixture-history@example.invalid',FALSE,'sent',1,now())",own)
    return own,photo,task,taskphoto,equip,doc
async def forbidden(conn,sql):
    try:await conn.execute(sql)
    except (asyncpg.InsufficientPrivilegeError,asyncpg.UndefinedColumnError,asyncpg.UndefinedTableError,asyncpg.ReadOnlySQLTransactionError):return
    raise AssertionError("unapproved role operation")
async def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("CONTROL_PRIVATE_CI_DSN")==DSN and os.environ.get("DATABASE_URL")==DSN
    p=await asyncpg.connect(DSN)
    try:own,photo,task,taskphoto,equip,doc=await fixture(p)
    finally:await p.close()
    pool=await asyncpg.create_pool(READER,min_size=1,max_size=2)
    try:
        async with pool.acquire() as conn:
            assert await conn.fetchval("SELECT current_user")=="wokker_control_full_privileged_reader"
            assert await conn.fetchval("SELECT current_schema()")==SCHEMA and await conn.fetchval("SHOW default_transaction_read_only")=="on"
            assert await conn.fetchval("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN('r','p','v','m','f') AND (has_table_privilege(c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))""")==0
            assert await conn.fetchval("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=$1 AND c.relkind='v' AND has_table_privilege(c.oid,'SELECT')""",SCHEMA)==23
            assert await conn.fetchval("""SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT IN('pg_catalog','information_schema') AND p.prosecdef AND has_function_privilege(p.oid,'EXECUTE')""")==0
            assert await conn.fetchval("SELECT NOT has_database_privilege(current_database(),'TEMP')") is True
            for sql in ("SELECT password_hash FROM public.users","SELECT password_hash FROM users","SELECT * FROM public.control_checks","SELECT * FROM control_sessions","SELECT * FROM public.control_email_outbox","SELECT next_attempt_at FROM control_email_outbox","UPDATE control_checks SET score=0","CREATE TABLE control_full_privileged_read.nope(id int)","SELECT full_name FROM control_guest_identity_history"):
                await forbidden(conn,sql)
        async def resolve(uid,client):
            # Privileged lane only genuine owner. HR/ordinary/guest need separate
            # approved gateway and roles; no nonowner use of this broad evidence lane.
            if uid!=OWNER:return None,None
            async with pool.acquire() as conn:
                row=await conn.fetchrow("""SELECT user_id,login,full_name,position,is_admin,is_super_admin,is_blocked,is_fired,permissions,restaurant_key FROM users WHERE user_id=$1""",uid)
            return (dict(row),None) if row else (None,None)
        key=b"p"*32;app=w.build_fixture_app(pool,resolve,key,os.getuid())
        d=datetime.date.today().isoformat()
        period={"start":d,"end":d}
        body={"id":own};taskbody={"id":task};photo_body={"id":own,"photo_id":str(photo)}
        evidence={"id":task,"kind":"before","photo_id":str(photo)}
        cases=[
            ("me",{}),("settings",{}),("restaurants",{}),("templates",{}),("assignment-catalog",{}),("guests",{}),("checks",{}),
            ("checks/report",body),("checks/operational",body),("checks/operational/pdf",body),("checks/report/photo",photo_body),
            ("receipts",{}),("receipts/file",body),("tasks",{}),("tasks/assignees",taskbody),("tasks/evidence",taskbody),
            ("tasks/evidence/photo",evidence),("checks/operational/evidence",evidence),("tasks/history",taskbody),
            ("haccp/equipment",{}),("haccp/readings",{"equipment_id":equip,**period}),("schedules",{}),("academy/statistics",{}),("documents",{}),("documents/read",{"version_id":doc}),
            ("checks/photos",body),("tasks/photos",taskbody),("analytics",period),("analytics/trends",period),("analytics/corrections",period),("analytics/rating",period),
            ("reports/manage/list",{}),("reports/manage/get",body),("reports/manage/version",{"id":own,"revision":1}),("reports/manage/photo",{"id":own,"photo_id":str(photo),"revision":1}),
            ("checks/registry",{}),("email/settings",{})]
        mobile_cases=[("checks/archive/list",{}),("checks/archive/detail",body),("checks/self-catalog",{})]
        # Remaining exact protected binary GETs and native forms, all source routes.
        with tempfile.TemporaryDirectory() as td:
            sock=str(Path(td)/"control.sock");runner=web.AppRunner(app,access_log=None);await runner.setup();site=web.UnixSite(runner,sock);await site.start()
            seen=set()
            try:
                async with ClientSession(connector=UnixConnector(path=sock)) as http:
                    async def request(path,data=None,client="desktop",method="POST",form=False):
                        user,scope=await resolve(OWNER,client);pin=a.authorize(user,client,scope).pin
                        body=(urlencode(data).encode() if form else json.dumps(data or {},ensure_ascii=False,separators=(",",":")).encode()) if method=="POST" else b""
                        headers=w.envelope(key,method,path,body,OWNER,client,pin)
                        if method=="POST":headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
                        async with http.request(method,"http://control"+path,data=body if method=="POST" else None,headers=headers) as res:return res.status,await res.read(),dict(res.headers)
                    for route,data in cases:
                        path="/api/control/"+route;st,b,h=await request(path,data)
                        assert st==200,(path,st,b[:150]);seen.add(("POST",path))
                        if route=="email/settings":assert any(x["recipient"]=="fixture-history@example.invalid" for x in json.loads(b)["history"])
                    for route,data in mobile_cases:
                        path="/api/control/"+route;st,b,h=await request(path,data,client="mobile")
                        assert st==200,(path,st,b[:150]);seen.add(("POST",path))
                    for route in ("checks/operational/download","checks/archive/download"):
                        path="/api/control/"+route;st,b,h=await request(path,{"id":str(own),"kind":"control-mobile","session_hint":"fixture-form"},client="mobile",form=True)
                        assert st==200 and b.startswith(b"%PDF"),(path,st,b[:150]);seen.add(("POST",path))
                    for route,n in (("photos",photo),("task-photos",taskphoto)):
                        path="/api/control/"+route+"/"+str(n);st,b,h=await request(path,method="GET")
                        assert st==200 and Image.open(io.BytesIO(b)).size==(48,32),(path,st);seen.add(("GET","/api/control/"+route+"/{id:\\d+}"))
                    expected={(r["method"],r["path"]) for r in w.MANIFEST["routes"] if r["authority"] in ("read_or_catalog","protected_binary_or_evidence")} - {("POST","/api/control/notifications"),("POST","/api/control/checks/draft")}
                    assert seen==expected,(expected-seen,seen-expected)
                    # Explicitly prove held write/guest endpoints don't use privileged role.
                    for route in ("checks/draft/save","checks/draft","notifications","guest/logout","login","email/settings/save"):
                        assert (await request("/api/control/"+route,{}))[0]==403
            finally:await runner.cleanup()
    finally:await pool.close()
    print("CONTROL_PRIVILEGED_READ_23_VIEWS_44_ORIGINAL_ENDPOINTS_NO_RAW_ACL_GITHUB_OK")
if __name__=="__main__":asyncio.run(main())
