"""Original native private read transport against migrated GitHub-only PostgreSQL."""
import asyncio,base64,io,json,os,tempfile
from pathlib import Path
from urllib.parse import urlencode
import asyncpg
from aiohttp import ClientSession,UnixConnector,web
from PIL import Image
from deploy.control_full_off import native_authority as a,private_control_sidecar as w

DSN="postgresql://postgres:ci@127.0.0.1:5432/postgres"
OWNER=7812101;TU=7812102;OTHER=7812103;GUEST=7812104
A="control-private-ci-a";B="control-private-ci-b";C="control-private-ci-c"
definition={"title":"GitHub CI audit","category":"audit","sections":[{"title":"Кухня","questions":[{"text":"Чистота","type":"yes_no_na","weight":5,"required":True,"critical":False,"photo_required":True,"comment_required":False,"create_task":False}]}]}
async def setup(conn):
    assert await conn.fetchval("SELECT current_database()")=="postgres"
    assert await conn.fetchval("SELECT count(*) FROM users WHERE user_id=ANY($1::bigint[])",[OWNER,TU,OTHER,GUEST])==0
    await conn.execute("INSERT INTO restaurants(key,name) VALUES($1,'CI private A'),($2,'CI private B'),($3,'CI private C'),('control-private-ci-closed','CI closed')",A,B,C)
    await conn.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,is_super_admin,permissions)
      VALUES($1,'CI owner','private-ci-owner','Администратор',$5,TRUE,TRUE,'{}'),
      ($2,'CI TU','private-ci-tu','Территориальный управляющий',$5,FALSE,FALSE,'{"control_access":true}'),
      ($3,'CI other','private-ci-other','Территориальный управляющий',$6,FALSE,FALSE,'{"control_access":true}'),
      ($4,'CI guest','private-ci-guest','Тайный гость',$5,FALSE,FALSE,'{"control_access":true}')""",OWNER,TU,OTHER,GUEST,A,B)
    await conn.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key IN($2,$3)",TU,A,C)
    await conn.execute("UPDATE restaurants SET territory_manager_id=$1 WHERE key=$2",OTHER,B)
    await conn.execute("UPDATE restaurants SET force_status='closed' WHERE key='control-private-ci-closed'")
    tid=await conn.fetchval("INSERT INTO control_templates(title,created_by) VALUES('GitHub CI audit',$1) RETURNING id",OWNER)
    vid=await conn.fetchval("INSERT INTO control_template_versions(template_id,version,definition) VALUES($1,1,$2::jsonb) RETURNING id",tid,json.dumps(definition))
    answer=json.dumps({"0:0":{"value":"yes","comment":"GitHub CI only"}})
    async def completed(rest,actor,ordinal):
        return await conn.fetchval("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_by,completed_at,answers,score,self_started_by)
          VALUES($1,$2,$3,now()+$5::int*interval '1 minute',$4,now(),$6::jsonb,100,$4) RETURNING id""",rest,vid,OWNER,actor,ordinal,answer)
    own=await completed(A,TU,1);foreign=await completed(B,OTHER,2);same_other=await completed(C,OTHER,3)
    img=io.BytesIO();Image.new("RGB",(48,32),"white").save(img,format="PNG");raw=img.getvalue()
    photo=await conn.fetchval("""INSERT INTO control_check_photos(check_id,question_key,uploaded_by,content_type,content,gallery_slot)
        VALUES($1,'0:0',$2,'image/png',$3,0) RETURNING id""",own,TU,raw)
    return own,foreign,same_other,photo,raw

async def main():
    # Explicit hosted CI, local disposable instance ONLY. Never default to env DB.
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("CONTROL_PRIVATE_CI_DSN")==DSN and os.environ.get("DATABASE_URL")==DSN
    pool=await asyncpg.create_pool(DSN,min_size=1,max_size=3)
    try:
        async with pool.acquire() as conn:own,foreign,same_other,photo,raw=await setup(conn)
        async def resolve(uid,client):
            async with pool.acquire() as conn:
                row=await conn.fetchrow("""SELECT user_id,login,full_name,position,is_admin,is_super_admin,is_blocked,is_fired,permissions,restaurant_key FROM users WHERE user_id=$1""",uid)
                if not row:return None,None
                scope=None
                if client=="mobile" and uid in (TU,OTHER):
                    rows=await conn.fetch("""SELECT key FROM restaurants WHERE territory_manager_id=$1 AND COALESCE(force_status,'open')<>'closed' AND lower(btrim(key))<>'office' AND lower(btrim(name))<>'офис' ORDER BY key""",uid)
                    scope=[r["key"] for r in rows]
            return dict(row),scope
        key=b"d"*32;app=w.build_fixture_app(pool,resolve,key,os.getuid())
        with tempfile.TemporaryDirectory() as td:
            sock=str(Path(td)/"reader.sock");runner=web.AppRunner(app,access_log=None);await runner.setup();site=web.UnixSite(runner,sock);await site.start()
            try:
                async with ClientSession(connector=UnixConnector(path=sock)) as http:
                    async def request(path,uid=OWNER,client="desktop",data=None,form=False,force_pin=None):
                        principal,scope=await resolve(uid,client)
                        pin=force_pin or a.authorize(principal,client,scope).pin
                        body=urlencode(data).encode() if form else json.dumps(data or {},ensure_ascii=False,separators=(",",":")).encode()
                        headers=w.envelope(key,"POST",path,body,uid,client,pin)
                        headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
                        async with http.post("http://control"+path,data=body,headers=headers) as res:return res.status,await res.read(),dict(res.headers)
                    st,body,_=await request("/api/control/me");assert st==200 and json.loads(body)["full_name"]=="CI owner"
                    st,body,_=await request("/api/control/restaurants");assert st==200 and "control-private-ci-closed" not in {r["key"] for r in json.loads(body)["restaurants"]}
                    st,body,_=await request("/api/control/checks/report",data={"id":foreign});assert st==200
                    st,body,_=await request("/api/control/checks/report",TU,"mobile",{"id":own});assert st==200 and json.loads(body)["report"]["id"]==own
                    for cid in (foreign,same_other):
                        st,_,_=await request("/api/control/checks/report",TU,"mobile",{"id":cid});assert st==404
                    st,img,h=await request("/api/control/checks/report/photo",TU,"mobile",{"id":own,"photo_id":str(photo)});assert st==200 and Image.open(io.BytesIO(img)).size==(48,32) and h["Content-Type"]=="image/png"
                    st,_,_=await request("/api/control/checks/report/photo",TU,"mobile",{"id":foreign,"photo_id":str(photo)});assert st==404
                    st,pdf,h=await request("/api/control/checks/operational/download",TU,"mobile",{"id":str(own),"kind":"control-mobile","session_hint":"fixture-native-form"},form=True)
                    assert st==200 and pdf.startswith(b"%PDF") and h["Content-Type"]=="application/pdf" and "attachment" in h["Content-Disposition"]
                    st,_,_=await request("/api/control/me",GUEST,"mobile",force_pin="0"*64);assert st==403
                    st,_,_=await request("/api/control/checks/draft/save",TU,"mobile",{"id":own});assert st==403
                    async with pool.acquire() as conn:
                        before=await conn.fetchval("SELECT count(*) FROM control_notifications")
                    st,_,_=await request("/api/control/notifications",OWNER,"desktop");assert st==403
                    async with pool.acquire() as conn:
                        assert await conn.fetchval("SELECT count(*) FROM control_notifications")==before
                        oldpin=a.authorize((await resolve(TU,"mobile"))[0],"mobile",[A,C]).pin
                        await conn.execute("UPDATE users SET is_blocked=TRUE WHERE user_id=$1",TU)
                    st,_,_=await request("/api/control/me",TU,"mobile",force_pin=oldpin);assert st==403
            finally:await runner.cleanup()
    finally:await pool.close()
    print("CONTROL_ORIGINAL_NATIVE_UNIX_MIGRATED_PG_READ_SCOPE_PDF_PHOTO_OK")
if __name__=="__main__":asyncio.run(main())
