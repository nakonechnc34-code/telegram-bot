"""Test-only privacy-minimized Control archive list / independent process.
No production credentials, routes, SQL migrations, photo/PDF writers or jobs.
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

import psycopg2
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,PublicFormat,NoEncryption

MARKER="WOKKER_CONTROL_PROJECTION_FIXTURE"
ROOT=Path(__file__).resolve().parents[1]
BASE="127.0.0.1:5432/wokker_control_split_fixture"
ADMIN="postgresql://wokker_fixture_admin:fixture_admin_only@"+BASE
OPERATOR="postgresql://wokker_fixture_operator:fixture_operator_only@"+BASE
CORE="postgresql://wokker_fixture_core:fixture_core_only@"+BASE
READER="postgresql://wokker_fixture_archive:fixture_reader_only@"+BASE
DSNS={"operator":OPERATOR,"core":CORE,"reader":READER}
PORTS={"core":18097,"bridge":18096,"reader":18098}
PATH="/api/control/checks/archive/list"
DETAIL="/api/control/checks/archive/detail"
DOMAIN=b"wokker-control-archive-fixture-v1\x00"
TTL=5


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()


def encode(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def decode(value):
    raw=base64.b64decode(value+"="*((-len(value))%4),altchars=b"-_",validate=True)
    if encode(raw)!=value:raise ValueError()
    return raw


def proof(signer,challenge,scope,raw):
    issued=int(time.time())
    obj={**challenge,"scope":scope,"body_sha256":hashlib.sha256(raw).hexdigest(),
         "method":"POST","path":PATH,"issued":issued,"expires":issued+TTL}
    data=canonical(obj)
    return encode(data)+"."+encode(signer.sign(DOMAIN+data))


class Challenges:
    def __init__(self,public):
        self.public=public
        self.epoch=secrets.token_urlsafe(24)
        self.pending={}

    def issue(self):
        now=time.monotonic()
        self.pending={k:v for k,v in self.pending.items() if v>now}
        if len(self.pending)>=64:raise ValueError()
        nonce=secrets.token_urlsafe(24)
        self.pending[nonce]=now+TTL
        return {"epoch":self.epoch,"nonce":nonce}

    def consume(self,token,raw,path,method):
        if len(token)>8192 or token.count(".")!=1:raise ValueError()
        a,b=token.split(".")
        data,sig=decode(a),decode(b)
        self.public.verify(sig,DOMAIN+data)
        obj=json.loads(data)
        if canonical(obj)!=data or set(obj)!={"epoch","nonce","scope","body_sha256","method","path","issued","expires"}:
            raise ValueError()
        now=int(time.time())
        scope=obj["scope"]
        if (obj["epoch"]!=self.epoch or obj["method"]!=method or method!="POST" or obj["path"]!=path or path!=PATH
            or obj["body_sha256"]!=hashlib.sha256(raw).hexdigest() or type(obj["issued"]) is not int
            or type(obj["expires"]) is not int or obj["expires"]-obj["issued"]!=TTL or not obj["issued"]<=now<obj["expires"]
            or type(scope) is not list or len(scope)!=2 or scope[0] not in ("network","own")
            or (scope[0]=="network" and scope[1] is not None)
            or (scope[0]=="own" and scope[1] is not None and (type(scope[1]) is not str or len(scope[1])>150))
            or self.pending.get(obj["nonce"],0)<=time.monotonic()):
            raise ValueError()
        del self.pending[obj["nonce"]]
        return scope


def guard(mode):
    if (os.getenv(MARKER)!="1" or os.getenv("DATABASE_URL")!=DSNS[mode] or (ROOT/".env").exists()
        or os.getenv("RUN_MIGRATIONS")!=("true" if mode=="operator" else "false")):
        raise RuntimeError("isolated fixture required")
    for name in ("connect","connect_ex"):
        original=getattr(socket.socket,name)
        def local(sock,address,_fn=original):
            if isinstance(address,tuple) and address[0] not in ("127.0.0.1","::1"):raise RuntimeError("external transport disabled")
            return _fn(sock,address)
        setattr(socket.socket,name,local)
    original_lookup=socket.getaddrinfo
    def local_lookup(host,*args,**kwargs):
        if host not in (None,"127.0.0.1","::1","localhost"):raise RuntimeError("external DNS disabled")
        return original_lookup(host,*args,**kwargs)
    socket.getaddrinfo=local_lookup


async def core():
    from aiohttp import web,ClientSession,ClientTimeout
    import app,db
    from routes.control import control_user
    from routes.control_mobile_archive import policy,validated_list
    await db.init_async_pool()
    signer=Ed25519PrivateKey.from_private_bytes(decode(os.environ["FIXTURE_CORE_SIGNER"]))
    assert not os.getenv("FIXTURE_READER_PUBLIC")
    h={"Cache-Control":"no-store"}
    async def bridge(request):
        if (request.raw_path!=PATH or request.host.lower()!="wokkeruser.ru" or "X-Wokker-Portal" in request.headers or "Cookie" in request.headers
            or "X-Fixture-Assertion" in request.headers or len(request.headers.getall("Authorization",[]))!=1
            or request.headers.getall("Origin",[]) not in ([],["https://wokkeruser.ru"])):
            return web.json_response({"error":"forbidden"},status=403,headers=h)
        user=await control_user(request)
        access=policy(user)
        if access is None:return web.json_response({"error":"forbidden"},status=403,headers=h)
        if request.content_type!="application/json" or not 0<(request.content_length or 0)<=8192:
            return web.json_response({"error":"invalid_request"},status=400,headers=h)
        raw=await request.read()
        try:validated_list(json.loads(raw))
        except (ValueError,TypeError):return web.json_response({"error":"invalid_request"},status=400,headers=h)
        scope=[access[0],user.get("restaurant_key") if access[0]=="own" else None]
        # Never pass guest identity, user record, token, or author disclosure grant.
        try:
            async with ClientSession(timeout=ClientTimeout(total=3)) as client:
                async with client.post("http://127.0.0.1:18098/challenge") as rr:
                    if rr.status!=200:raise ValueError()
                    challenge=await rr.json()
                signed=proof(signer,challenge,scope,raw)
                async with client.post("http://127.0.0.1:18098"+PATH,data=raw,headers={
                    "X-Fixture-Assertion":signed,"Content-Type":"application/json"}) as rr:
                    return web.json_response(await rr.json(),status=rr.status,headers=h)
        except Exception:return web.json_response({"error":"reader_unavailable"},status=503,headers=h)
    async def ready(request):return web.json_response({"status":"ready"})
    boundary=web.Application(client_max_size=8192)
    boundary.router.add_post(PATH,bridge)
    boundary.router.add_get("/readyz",ready)
    runners=[web.AppRunner(app.app,access_log=None),web.AppRunner(boundary,access_log=None)]
    try:
        for runner,port in zip(runners,(18097,18096)):
            await runner.setup()
            await web.TCPSite(runner,"127.0.0.1",port).start()
        await asyncio.Event().wait()
    finally:
        for runner in runners:await runner.cleanup()
        await db.close_async_pool()
        db.close_pool()


async def projected_list(conn,scope,body):
    from routes.control_mobile_archive import validated_list,summary
    k,rest,region,start,end,offset=validated_list(body)
    rows=[] if scope[0]=="own" and not scope[1] else await conn.fetch("""
        SELECT key,name,opaque_group FROM fixture_archive.visible_restaurants
        WHERE ($1::text IS NULL OR key=$1) ORDER BY lower(name),key""",scope[1] if scope[0]=="own" else None)
    groups,directory={},{}
    for row in rows:
        group=row["opaque_group"]
        label="Без территории" if group is None else groups.setdefault(group,f"Территория {len(groups)+1} · {row['name']}")
        directory[row["key"]]={"key":row["key"],"name":row["name"],"territory":label}
    keys=[x["key"] for x in directory.values() if (not rest or x["key"]==rest) and (not region or x["territory"]==region)]
    rows=await conn.fetch("""SELECT id,restaurant_key,completed_at,score,guest
        FROM fixture_archive.visible_checks WHERE restaurant_key=ANY($1::text[])
        AND ($2::text='all' OR ($2::text='guest')=guest)
        AND ($3::date IS NULL OR (completed_at AT TIME ZONE 'Europe/Moscow')::date >= $3)
        AND ($4::date IS NULL OR (completed_at AT TIME ZONE 'Europe/Moscow')::date <= $4)
        ORDER BY completed_at DESC,id DESC LIMIT 51 OFFSET $5""",keys,k,start,end,offset)
    return {"items":[summary(r,directory) for r in rows[:50]],"restaurants":list(directory.values()),"more":len(rows)>50}


async def reader():
    import asyncpg
    from aiohttp import web
    from routes import control_mobile_archive
    assert "app" not in sys.modules and "db" not in sys.modules
    assert not os.getenv("FIXTURE_CORE_SIGNER")
    challenges=Challenges(Ed25519PublicKey.from_public_bytes(decode(os.environ["FIXTURE_READER_PUBLIC"])))
    pool=await asyncpg.create_pool(READER,min_size=1,max_size=2,statement_cache_size=0,command_timeout=4,
                                  server_settings={"default_transaction_read_only":"on"})
    async def ready(request):return web.json_response({"status":"ready"})
    async def challenge(request):
        try:return web.json_response(challenges.issue())
        except Exception:return web.json_response({"error":"busy"},status=503)
    async def read(request):
        if (request.raw_path!=PATH or "Cookie" in request.headers or "Authorization" in request.headers
            or "X-Wokker-Portal" in request.headers or len(request.headers.getall("X-Fixture-Assertion",[]))!=1
            or request.content_type!="application/json"):
            return web.json_response({"error":"forbidden"},status=403)
        raw=await request.read()
        try:
            scope=challenges.consume(request.headers["X-Fixture-Assertion"],raw,request.raw_path,request.method)
            body=json.loads(raw)
            control_mobile_archive.validated_list(body)
        except Exception:return web.json_response({"error":"forbidden"},status=403)
        async with pool.acquire(timeout=2) as conn,conn.transaction(isolation="repeatable_read",readonly=True):
            result=await projected_list(conn,scope,body)
        return web.json_response(result,headers={"Cache-Control":"no-store"})
    app=web.Application(client_max_size=8192)
    app.router.add_get("/readyz",ready);app.router.add_post("/challenge",challenge);app.router.add_post(PATH,read)
    runner=web.AppRunner(app,access_log=None)
    try:
        await runner.setup();await web.TCPSite(runner,"127.0.0.1",18098).start();await asyncio.Event().wait()
    finally:await runner.cleanup();await pool.close()


def child(mode):
    guard(mode)
    if mode=="operator":
        import app,db
        app.run_migrations();db.close_pool()
    else:asyncio.run(core() if mode=="core" else reader())


def process(mode,tmp_path,signer=None):
    env={"PATH":os.environ["PATH"],"HOME":str(tmp_path),"PYTHONPATH":str(ROOT),"PYTHONDONTWRITEBYTECODE":"1",
         MARKER:"1","ENV":"production","DATABASE_URL":DSNS[mode],
         "RUN_MIGRATIONS":"true" if mode=="operator" else "false",
         "ADMIN_LOGIN":"adm01","ADMIN_PASSWORD":"synthetic_app_fixture_only","WOKKER_VENDOR_WORKER_MODE":"off"}
    if mode=="core":env["FIXTURE_CORE_SIGNER"]=encode(signer.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
    if mode=="reader":
        env.pop("ADMIN_PASSWORD");env.pop("ADMIN_LOGIN")
        env["FIXTURE_READER_PUBLIC"]=encode(signer.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw))
    return subprocess.Popen([sys.executable,str(Path(__file__).resolve()),mode],env=env,cwd=ROOT)


def request(mode,path,body=None,token=None,status=200,headers=None,raw=None):
    info={"Host":"wokkeruser.ru"} if mode=="bridge" else {}
    info.update(headers or {})
    if token:info["Authorization"]="Bearer "+token
    data=None
    if body is not None or raw is not None:
        data=raw if raw is not None else json.dumps(body).encode()
        info["Content-Type"]="application/json"
    req=Request(f"http://127.0.0.1:{PORTS[mode]}{path}",data=data,headers=info)
    try:reply=urlopen(req,timeout=4)
    except HTTPError as reply:
        assert reply.code==status,(mode,path,reply.code)
        return json.load(reply) if reply.headers.get("Content-Type","").startswith("application/json") else None
    with reply:
        assert reply.status==status
        return json.load(reply)


def wait_ready(mode,proc):
    for _ in range(100):
        assert proc.poll() is None,(mode,"exited")
        try:return request(mode,"/readyz")
        except (URLError,TimeoutError):time.sleep(.2)
    raise AssertionError("readiness timeout")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)


def test_control_archive_projection_separate_process(tmp_path):
    if os.getenv(MARKER)!="1":pytest.skip("disposable PostgreSQL17 only")
    if os.getenv("DATABASE_URL")!=CORE:pytest.fail("unexpected database target")
    with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
        cur.execute("SELECT current_database(),current_user::text,current_setting('server_version_num')::integer/10000")
        assert cur.fetchone()==("wokker_control_split_fixture","wokker_fixture_admin",17)
        for role,password in (("operator","fixture_operator_only"),("core","fixture_core_only"),("archive","fixture_reader_only")):
            cur.execute("CREATE ROLE wokker_fixture_"+role+" LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT",(password,))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cur.execute("REVOKE TEMP ON DATABASE wokker_control_split_fixture FROM PUBLIC")
        cur.execute("GRANT CREATE ON DATABASE wokker_control_split_fixture TO wokker_fixture_operator")
        cur.execute("GRANT USAGE,CREATE ON SCHEMA public TO wokker_fixture_operator")
        cur.execute("GRANT USAGE ON SCHEMA public TO wokker_fixture_core")
        cur.execute("REVOKE USAGE ON SCHEMA public FROM PUBLIC")
        cur.execute("ALTER ROLE wokker_fixture_archive SET default_transaction_read_only=on")
    assert process("operator",tmp_path).wait(timeout=100)==0
    tokens={};users={};ids={}
    roles=[("tu","Территориальный управляющий",True,False),("aud","Аудитор",False,False),
           ("guest","Тайный гость",False,False),("hr","HR",True,False),("project","Руководитель проекта",True,False),
           ("owner","Администратор",True,True),("admin","Администратор",True,False),("local","Администратор",True,False),
           ("other","УС",False,False),("former","Сотрудник",False,False),("desktop","Администратор",True,True)]
    with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
        cur.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
        cur.execute("GRANT SELECT ON users,restaurants,control_guest_identity_history,control_sessions,control_checks,control_template_versions,control_check_photos,web_sessions TO wokker_fixture_core")
        cur.execute("GRANT SELECT(restaurant_key,window_text) ON procurement_receiving TO wokker_fixture_core")
        cur.execute("GRANT DELETE ON control_sessions TO wokker_fixture_core")
        cur.execute("GRANT EXECUTE ON FUNCTION control_guest_evidence_public(control_checks) TO wokker_fixture_core")
        cur.execute("INSERT INTO restaurants(key,name,force_status) VALUES('archive-a','Archive Test A','open'),('archive-b','Archive Test B','open'),('archive-closed','Archive Closed','temporary_closed'),('archive-office','Офис','open')")
        for i,(name,position,admin,owner) in enumerate(roles):
            uid=989100+i;users[name]=uid;token=f"{i:064x}";tokens[name]=token
            perms={"control_access":True}
            if name=="admin":perms["control_view_all"]=True
            cur.execute("""INSERT INTO users(user_id,full_name,login,position,restaurant_key,is_admin,is_super_admin,permissions)
                VALUES(%s,%s,%s,%s,'archive-a',%s,%s,%s::jsonb)""",(uid,"Author-"+name,"archive-"+name,position,admin,owner,json.dumps(perms)))
            cur.execute("INSERT INTO control_sessions(token_hash,user_id,client_kind) VALUES(%s,%s,%s)",
                        (hashlib.sha256(token.encode()).hexdigest(),uid,"desktop" if name=="desktop" else "mobile"))
        cur.execute("UPDATE restaurants SET territory_manager_id=CASE WHEN key IN ('archive-a','archive-office') THEN %s::bigint ELSE %s::bigint END WHERE key LIKE 'archive-%%'",(users["tu"],users["owner"]))
        cur.execute("INSERT INTO control_guest_identity_history(user_id,full_name,login) VALUES(%s,'Author-former','archive-former')",(users["former"],))
        cur.execute("INSERT INTO control_templates(title,created_by) VALUES('Archive Fixture',%s) RETURNING id",(users["owner"],))
        template=cur.fetchone()[0];defs={}
        for i,category in enumerate(("audit","mystery_guest","unknown"),1):
            definition={"title":"SECRET-SYNTHETIC-TEMPLATE","category":category,"sections":[{"title":"SECRET-SECTION","questions":[{"text":"SECRET-QUESTION","type":"yes_no_na","weight":1}]}]}
            cur.execute("INSERT INTO control_template_versions(template_id,version,definition) VALUES(%s,%s,%s::jsonb) RETURNING id",(template,i,json.dumps(definition)))
            defs[category]=cur.fetchone()[0]
        for name,rest,cat,who,state,complete,guest in (
            ("op","archive-a","audit","aud","active",True,False),("guest","archive-b","mystery_guest","guest","active",True,True),
            ("historic","archive-b","audit","former","active",True,False),("draft","archive-b","audit","aud","active",False,False),
            ("trash","archive-a","audit","aud","trash",True,False),("closed","archive-closed","audit","aud","active",True,False),
            ("office","archive-office","audit","aud","active",True,False),("unknown","archive-a","unknown","aud","active",True,False)):
            cur.execute("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_at,completed_by,score,answers,report_state,guest_id)
                VALUES(%s,%s,%s,TIMESTAMPTZ '2090-01-01 22:10+00'+%s*INTERVAL '1 minute',CASE WHEN %s THEN TIMESTAMPTZ '2090-01-01 22:10+00'+%s*INTERVAL '1 minute' END,%s,94,%s::jsonb,%s,%s) RETURNING id""",
                (rest,defs[cat],users["owner"],len(ids),complete,len(ids),users[who] if complete else None,json.dumps({"0:0":{"value":"yes","comment":"SECRET-COMMENT"}}),state,users["guest"] if guest else None))
            ids[name]=cur.fetchone()[0]
        # Do not expose guest_id, completed_by, raw definition/answers, photos or
        # territory_manager_id to reader. Opaque grouping is equivalent for list.
        from routes.control_mobile_archive import VISIBLE,COMPLETE,GUEST
        cur.execute("CREATE SCHEMA fixture_archive")
        cur.execute(f"""CREATE VIEW fixture_archive.visible_restaurants WITH(security_barrier=true) AS
            SELECT r.key,r.name,CASE WHEN r.territory_manager_id IS NULL THEN NULL
                ELSE dense_rank() OVER(ORDER BY r.territory_manager_id) END AS opaque_group
            FROM public.restaurants r WHERE {VISIBLE}""")
        cur.execute(f"""CREATE VIEW fixture_archive.visible_checks WITH(security_barrier=true) AS
            SELECT c.id,c.restaurant_key,c.completed_at,c.score,{GUEST} AS guest
            FROM public.control_checks c JOIN public.control_template_versions v ON v.id=c.version_id
            JOIN public.restaurants r ON r.key=c.restaurant_key WHERE {VISIBLE} AND {COMPLETE}""")
        cur.execute("REVOKE ALL ON SCHEMA fixture_archive FROM PUBLIC")
        cur.execute("GRANT USAGE ON SCHEMA fixture_archive TO wokker_fixture_archive")
        cur.execute("GRANT SELECT ON fixture_archive.visible_checks,fixture_archive.visible_restaurants TO wokker_fixture_archive")
    with psycopg2.connect(READER) as conn,conn.cursor() as cur:
        cur.execute("""SELECT current_setting('default_transaction_read_only'),
            has_schema_privilege('public','USAGE'),has_schema_privilege('fixture_archive','CREATE'),
            has_table_privilege((SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='users'),'SELECT'),has_table_privilege((SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='control_sessions'),'SELECT'),
            has_column_privilege((SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='control_checks'),'guest_id','SELECT'),
            has_column_privilege((SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='control_checks'),'completed_by','SELECT'),
            has_column_privilege((SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='control_checks'),'answers','SELECT'),
            has_column_privilege((SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='control_template_versions'),'definition','SELECT'),
            has_table_privilege((SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname='control_check_photos'),'SELECT'),
            has_table_privilege('fixture_archive.visible_checks','INSERT,UPDATE,DELETE')""")
        assert cur.fetchone()==("on",False,False,False,False,False,False,False,False,False,False)
        cur.execute("SELECT guest FROM fixture_archive.visible_checks ORDER BY id")
        assert sorted(x[0] for x in cur.fetchall())==[False,False,True]
    signer=Ed25519PrivateKey.generate()
    core_proc=process("core",tmp_path,signer)
    reader_proc=None
    try:
        assert wait_ready("core",core_proc)=={"status":"ready"}
        assert wait_ready("bridge",core_proc)=={"status":"ready"}
        reader_proc=process("reader",tmp_path,signer)
        assert wait_ready("reader",reader_proc)=={"status":"ready"}
        body={"from":"2090-01-02","to":"2090-01-02"}
        for who in ("tu","aud","guest","hr","project","owner","admin","local"):
            original=request("core",PATH,body,tokens[who])
            result=request("bridge",PATH,body,tokens[who])
            assert result==original
            expected={ids["op"]} if who=="local" else {ids["op"],ids["guest"],ids["historic"]}
            assert {int(x["id"]) for x in result["items"]}==expected
            assert all("author" not in x for x in result["items"])
            assert all(x not in json.dumps(result) for x in ("Author-","SECRET-","guest_id","completed_by"))
            if who!="local":
                detail=request("core",DETAIL,{"id":ids["guest"]},tokens[who])["report"]
                assert ("author" in detail)==(who in ("hr","project","owner"))
        for who in ("other","desktop"):
            request("core",PATH,{},tokens[who],status=403)
            request("bridge",PATH,{},tokens[who],status=403)
        result=request("bridge",PATH,{**body,"kind":"guest","restaurant":"archive-b"},tokens["tu"])
        assert [int(x["id"]) for x in result["items"]]==[ids["guest"]]
        request("bridge",PATH,{"kind":"invalid"},tokens["tu"],status=400)
        request("bridge",PATH,body,tokens["tu"],status=403,headers={"X-Fixture-Assertion":"fake"})
        request("bridge",PATH,body,tokens["tu"],status=403,headers={"Host":"not-wokker.invalid"})
        request("reader",PATH,body,tokens["tu"],status=403)
        request("reader",DETAIL,{"id":ids["guest"]},status=404)
        request("reader","/api/control/checks/archive/download",{"id":ids["guest"]},status=404)
        request("reader","/api/control/checks/draft/photo",{},status=404)
        raw=b'{"kind":"guest"}'
        signed=proof(signer,request("reader","/challenge",{}),["network",None],raw)
        request("reader",PATH,raw=b'{"kind":"op"}',headers={"X-Fixture-Assertion":signed},status=403)
        assert [int(x["id"]) for x in request("reader",PATH,raw=raw,headers={"X-Fixture-Assertion":signed})["items"]]==[ids["guest"]]
        request("reader",PATH,raw=raw,headers={"X-Fixture-Assertion":signed},status=403)
        stale=proof(signer,request("reader","/challenge",{}),["network",None],raw)
        stop(reader_proc)
        assert request("core","/readyz")=={"status":"ready"}
        assert request("core",PATH,body,tokens["owner"])["items"]
        request("bridge",PATH,body,tokens["owner"],status=503)
        reader_proc=process("reader",tmp_path,signer)
        assert wait_ready("reader",reader_proc)=={"status":"ready"}
        request("reader",PATH,raw=raw,headers={"X-Fixture-Assertion":stale},status=403)
        assert request("bridge",PATH,body,tokens["tu"])==request("core",PATH,body,tokens["tu"])
        request("core","/api/control/logout",{},tokens["tu"])
        request("bridge",PATH,body,tokens["tu"],status=403)
        request("core",PATH,body,tokens["tu"],status=403)
        print("CONTROL_ARCHIVE_PROJECTION_PRIVACY_ROLE_RESTART_REVOCATION_OK")
    finally:
        if reader_proc is not None:stop(reader_proc)
        stop(core_proc)


if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in DSNS:raise RuntimeError("fixture required")
    child(sys.argv[1])
