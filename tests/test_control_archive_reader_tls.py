"""Actual mobile portal auth + private UID-bound reader + disposable PG16/17 TLS."""
import asyncio
import hashlib
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import Request,build_opener,HTTPRedirectHandler,urlopen
from urllib.error import HTTPError,URLError

import psycopg2
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,PublicFormat,NoEncryption

MARKER="CONTROL_ARCHIVE_READER_TLS_FIXTURE"
ROOT=Path(__file__).resolve().parents[1]
BASE="127.0.0.1:5432/wokker_control_archive_fixture"
ADMIN="postgresql://wokker_fixture_admin:fixture_admin_only@"+BASE
OPERATOR="postgresql://wokker_fixture_operator:fixture_operator_only@"+BASE
CORE="postgresql://wokker_fixture_core:fixture_core_only@"+BASE
READER="postgresql://wokker_control_archive_runtime:fixture_reader_only@pg-fixture.wokker.test:5432/wokker_control_archive_fixture?sslmode=verify-full"
PATH="/api/control/checks/archive/list"
DETAIL="/api/control/checks/archive/detail"
ROUTE={"baseline":18097,"gateway":18096}
LOGIN_PASSWORD="synthetic_app_fixture_only"


def guard(mode):
    expected=OPERATOR if mode=="operator" else CORE
    if (os.getenv(MARKER)!="1" or os.getenv("DATABASE_URL")!=expected or (ROOT/".env").exists()
        or os.getenv("RUN_MIGRATIONS")!=("true" if mode=="operator" else "false")):
        raise RuntimeError("isolated Control fixture required")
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


async def core(mode):
    from aiohttp import web
    import app,db
    await db.init_async_pool()
    runner=web.AppRunner(app.app,access_log=None)
    try:
        await runner.setup()
        await web.TCPSite(runner,"127.0.0.1",ROUTE[mode]).start()
        await asyncio.Event().wait()
    finally:
        await runner.cleanup();await db.close_async_pool();db.close_pool()


def child(mode):
    guard(mode)
    if mode=="operator":
        import app,db
        app.run_migrations();db.close_pool()
    else:asyncio.run(core(mode))


def process(mode,tmp_path,env_extra=None):
    env={"PATH":os.environ["PATH"],"HOME":str(tmp_path),"PYTHONPATH":str(ROOT),"PYTHONDONTWRITEBYTECODE":"1",
         MARKER:"1","ENV":"production","RUN_MIGRATIONS":"true" if mode=="operator" else "false",
         "DATABASE_URL":OPERATOR if mode=="operator" else CORE,"ADMIN_LOGIN":"adm01",
         "ADMIN_PASSWORD":LOGIN_PASSWORD,"WOKKER_VENDOR_WORKER_MODE":"off"}
    if mode!="operator":
        env.update({"WOKKER_PORTAL_PILOT":"1","WOKKER_PORTAL_PRIMARY":"1","WOKKER_PORTAL_SESSION_SECRET":"a4"*32})
    env.update(env_extra or {})
    return subprocess.Popen([sys.executable,str(Path(__file__).resolve()),mode],env=env,cwd=ROOT)


def reader_process(env):
    # Actual distinct non-root UID in hosted fixture, same private socket group.
    args=["sudo","-n","--","/usr/bin/setpriv","--reuid=65534","--regid="+str(os.getgid()),"--clear-groups",
          "/usr/bin/env","-i",
          "PATH=/usr/bin:/bin","HOME=/tmp","PYTHONPATH="+str(ROOT),"PYTHONDONTWRITEBYTECODE=1"]
    args.extend(k+"="+v for k,v in env.items())
    args.extend([sys.executable,"-m","scripts.control_archive_reader"])
    return subprocess.Popen(args,cwd=ROOT)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def request(mode,path,body=None,status=200,headers=None,raw=None,form=False,extra=False):
    info={"Host":"wokkeruser.ru"};info.update(headers or {})
    data=None
    if body is not None or raw is not None:
        data=raw if raw is not None else json.dumps(body).encode()
        info["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
    req=Request(f"http://127.0.0.1:{ROUTE[mode]}{path}",data=data,headers=info)
    try:reply=build_opener(NoRedirect()).open(req,timeout=5)
    except HTTPError as reply:
        assert reply.code==status,(mode,path,reply.code)
        if extra:return reply.read(),reply.headers
        return json.load(reply) if reply.headers.get("Content-Type","").startswith("application/json") else None
    with reply:
        assert reply.status==status,(mode,path,reply.status)
        if extra:return reply.read(),reply.headers
        return json.load(reply)


def wait_core(mode,proc):
    for _ in range(100):
        assert proc.poll() is None,(mode,"exited")
        try:return request(mode,"/readyz")
        except (URLError,TimeoutError):time.sleep(.2)
    raise AssertionError("core not ready")


def wait_reader(proc,path):
    from aiohttp import ClientSession,UnixConnector
    async def once():
        async with ClientSession(connector=UnixConnector(path=str(path))) as client:
            async with client.get("http://wokker-internal/readyz") as r:return r.status
    for _ in range(100):
        assert proc.poll() is None,"reader exited"
        try:
            if asyncio.run(once())==200:return
        except Exception:pass
        time.sleep(.2)
    raise AssertionError("reader not ready")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:proc.wait(timeout=15)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)


def context(login):
    # Actual central portal mobile first login + same-origin authorized module
    # launch ticket + real rendered shell context and bound grant.
    h={"Origin":"https://wokkeruser.ru","Sec-Fetch-Site":"same-origin"}
    body,headers=request("baseline","/api/portal/mobile/login",
        {"login":login,"password":LOGIN_PASSWORD},headers=h,extra=True)
    assert json.loads(body)["ok"]
    cookie=SimpleCookie()
    for val in headers.get_all("Set-Cookie",[]):cookie.load(val)
    h["Cookie"]="__Host-wokker_portal="+cookie["__Host-wokker_portal"].value
    _,headers=request("baseline","/api/portal/launch",raw=b"destination=%2Fmobile%2Fcontrol",
                      form=True,headers=h,status=303,extra=True)
    assert headers["Location"]=="/mobile/control"
    ticket=SimpleCookie()
    for val in headers.get_all("Set-Cookie",[]):ticket.load(val)
    launch={**h,"Cookie":h["Cookie"]+"; __Host-wokker_open="+ticket["__Host-wokker_open"].value}
    html,headers=request("baseline","/mobile/control",headers=launch,extra=True)
    nonce=re.search(rb'data-portal-control-context="([a-f0-9]{32})"',html)
    assert nonce
    grant=SimpleCookie()
    for val in headers.get_all("Set-Cookie",[]):grant.load(val)
    h["Cookie"]+="; __Secure-wokker_portal_control_mobile="+grant["__Secure-wokker_portal_control_mobile"].value
    h.update({"X-Wokker-Portal":"control-mobile","X-Wokker-Control-Context":nonce.group(1).decode()})
    return h


def test_private_reader_actual_portal_and_tls(tmp_path):
    if os.getenv(MARKER)!="1":pytest.skip("disposable PostgreSQL only")
    if os.getenv("DATABASE_URL")!=CORE:pytest.fail("unexpected database target")
    major=int(os.environ["CONTROL_ARCHIVE_TLS_MAJOR"])
    with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
        cur.execute("SELECT current_database(),current_user::text,current_setting('server_version_num')::integer/10000")
        assert cur.fetchone()==("wokker_control_archive_fixture","wokker_fixture_admin",major)
        for role,pw in (("operator","fixture_operator_only"),("core","fixture_core_only")):
            cur.execute("CREATE ROLE wokker_fixture_"+role+" LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT",(pw,))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cur.execute("REVOKE TEMP ON DATABASE wokker_control_archive_fixture FROM PUBLIC")
        cur.execute("GRANT USAGE,CREATE ON SCHEMA public TO wokker_fixture_operator")
        cur.execute("GRANT USAGE ON SCHEMA public TO wokker_fixture_core")
    assert process("operator",tmp_path).wait(timeout=100)==0
    users={};ids={}
    roles=[("tu","tuu01","Территориальный управляющий",True,False),("aud","aud01","Аудитор",False,False),
           ("guest","gst01","Тайный гость",False,False),("hr","hrr01","HR",True,False),
           ("project","prj01","Руководитель проекта",True,False),("admin","net01","Администратор",True,False),
           ("local","loc01","Администратор",True,False)]
    with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
        cur.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
        cur.execute("GRANT SELECT ON users,restaurants,control_guest_identity_history,control_sessions,control_checks,control_template_versions,control_check_photos,web_sessions TO wokker_fixture_core")
        cur.execute("GRANT SELECT(restaurant_key,window_text) ON procurement_receiving TO wokker_fixture_core")
        cur.execute("GRANT UPDATE(last_used_at) ON web_sessions TO wokker_fixture_core")
        cur.execute("GRANT UPDATE(last_seen_at) ON users TO wokker_fixture_core")
        cur.execute("GRANT INSERT,DELETE ON web_sessions TO wokker_fixture_core")
        cur.execute("GRANT EXECUTE ON FUNCTION control_guest_evidence_public(control_checks) TO wokker_fixture_core")
        cur.execute("SELECT user_id,password_hash FROM users WHERE login='adm01'")
        owner,pw=cur.fetchone();users["owner"]=owner
        cur.execute("INSERT INTO restaurants(key,name,force_status) VALUES('archive-a','Archive Test A','open'),('archive-b','Archive Test B','open'),('archive-closed','Archive Closed','temporary_closed'),('archive-office','Офис','open')")
        for i,(name,login,position,admin,ownerbit) in enumerate(roles):
            uid=989100+i;users[name]=uid
            perms={"control_access":True,"admin_access":True}
            if name=="admin":perms["control_view_all"]=True
            cur.execute("""INSERT INTO users(user_id,full_name,login,password_hash,position,restaurant_key,is_admin,is_super_admin,permissions)
                VALUES(%s,%s,%s,%s,%s,'archive-a',%s,%s,%s::jsonb)""",(uid,"Author-"+name,login,pw,position,admin,ownerbit,json.dumps(perms)))
        cur.execute("UPDATE restaurants SET territory_manager_id=CASE WHEN key IN ('archive-a','archive-office') THEN %s::bigint ELSE %s::bigint END WHERE key LIKE 'archive-%%'",(users["tu"],users["owner"]))
        cur.execute("INSERT INTO control_templates(title,created_by) VALUES('Archive Fixture',%s) RETURNING id",(users["owner"],))
        template=cur.fetchone()[0];defs={}
        for i,category in enumerate(("audit","mystery_guest","unknown"),1):
            definition={"title":"SECRET-SYNTHETIC-TEMPLATE","category":category,"sections":[{"title":"SECRET-SECTION","questions":[{"text":"SECRET-QUESTION","type":"yes_no_na","weight":1}]}]}
            cur.execute("INSERT INTO control_template_versions(template_id,version,definition) VALUES(%s,%s,%s::jsonb) RETURNING id",(template,i,json.dumps(definition)))
            defs[category]=cur.fetchone()[0]
        for name,rest,cat,who,state,complete,guest in (
            ("op","archive-a","audit","aud","active",True,False),("guest","archive-b","mystery_guest","guest","active",True,True),
            ("draft","archive-b","audit","aud","active",False,False),("trash","archive-a","audit","aud","trash",True,False),
            ("closed","archive-closed","audit","aud","active",True,False),("office","archive-office","audit","aud","active",True,False),
            ("unknown","archive-a","unknown","aud","active",True,False)):
            cur.execute("""INSERT INTO control_checks(restaurant_key,version_id,assigned_by,due_at,completed_at,completed_by,score,answers,report_state,guest_id)
                VALUES(%s,%s,%s,TIMESTAMPTZ '2090-01-01 22:10+00'+%s*INTERVAL '1 minute',CASE WHEN %s THEN TIMESTAMPTZ '2090-01-01 22:10+00'+%s*INTERVAL '1 minute' END,%s,94,%s::jsonb,%s,%s) RETURNING id""",
                (rest,defs[cat],users["owner"],len(ids),complete,len(ids),users[who] if complete else None,json.dumps({"0:0":{"value":"yes","comment":"SECRET-COMMENT"}}),state,users["guest"] if guest else None))
            ids[name]=cur.fetchone()[0]
    # The exact manual review-only DDL is applied ONLY to disposable fixture.
    with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
        cur.execute((ROOT/"docs/sql/control-archive-projection-review-only.sql").read_text())
        cur.execute("ALTER ROLE wokker_control_archive_runtime LOGIN PASSWORD 'fixture_reader_only'")
        cur.execute("ALTER ROLE wokker_control_archive_runtime SET default_transaction_read_only=on")
        cur.execute("SET search_path=pg_catalog")
        cur.execute("SHOW search_path");assert cur.fetchone()==("pg_catalog",)
        cur.execute("""SELECT c.relname,pg_get_viewdef(c.oid,false) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='wokker_control_archive_v1' ORDER BY c.relname""")
        view_defs=dict(cur.fetchall())
        view_hashes={name:hashlib.sha256(defn.encode()).hexdigest() for name,defn in view_defs.items()}
        assert len(view_hashes)==2
        print("CONTROL_ARCHIVE_VIEW_HASHES",major,view_hashes)
    with psycopg2.connect(READER,sslrootcert=os.environ["CONTROL_ARCHIVE_TLS_CA"]) as conn,conn.cursor() as cur:
        cur.execute("""SELECT has_table_privilege('public.users','SELECT'),
            has_column_privilege('public.control_checks','guest_id','SELECT'),
            has_column_privilege('public.control_checks','completed_by','SELECT'),
            has_column_privilege('public.control_checks','answers','SELECT'),
            has_column_privilege('public.control_template_versions','definition','SELECT'),
            has_table_privilege('public.control_sessions','SELECT'),has_table_privilege('public.control_check_photos','SELECT'),
            has_table_privilege('wokker_control_archive_v1.visible_checks','INSERT,UPDATE,DELETE')""")
        assert cur.fetchone()==(False,)*8
        cur.execute("SET LOCAL search_path=pg_catalog")
        cur.execute("SHOW search_path");assert cur.fetchone()==("pg_catalog",)
        cur.execute("""SELECT c.relname,pg_get_viewdef(c.oid,false) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='wokker_control_archive_v1' ORDER BY c.relname""")
        reader_hashes={name:hashlib.sha256(defn.encode()).hexdigest() for name,defn in cur.fetchall()}
        print("CONTROL_ARCHIVE_READER_HASHES",major,reader_hashes)
        assert reader_hashes==view_hashes
        cur.execute("SELECT guest FROM wokker_control_archive_v1.visible_checks")
        assert sorted(x[0] for x in cur.fetchall())==[False,True]
    shared=Path(tempfile.mkdtemp(prefix="wokker-ca-",dir="/tmp"));shared.chmod(0o755)
    ipc=shared/"ipc";ipc.mkdir()
    subprocess.run(["sudo","-n","chown","65534:"+str(os.getgid()),str(ipc)],check=True)
    subprocess.run(["sudo","-n","chmod","2750",str(ipc)],check=True)
    sock=ipc/"control-archive.sock"
    key=Ed25519PrivateKey.generate()
    private=shared/"signer";private.write_bytes(key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()));private.chmod(0o600)
    public=shared/"verifier";public.write_bytes(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw));public.chmod(0o644)
    ca=shared/"ca.crt";shutil.copyfile(os.environ["CONTROL_ARCHIVE_TLS_CA"],ca);ca.chmod(0o644)
    wrong=shared/"wrong.crt";shutil.copyfile(os.environ["CONTROL_ARCHIVE_TLS_WRONG_CA"],wrong);wrong.chmod(0o644)
    p="WOKKER_CONTROL_ARCHIVE_"
    common={p+"SOCKET":str(sock),p+"CORE_UID":str(os.geteuid()),p+"READER_UID":"65534",p+"SOCKET_GID":str(os.getgid()),
            p+"PUBLIC_KEY_SHA256":hashlib.sha256(public.read_bytes()).hexdigest()}
    core_env={**common,p+"CORE_ENABLED":"1",p+"PRIVATE_KEY_FILE":str(private)}
    reader_env={**common,p+"READER_ENABLED":"1",p+"PUBLIC_KEY_FILE":str(public),"RUN_MIGRATIONS":"false",
        p+"DB_URL":READER,p+"DB_HOST":"pg-fixture.wokker.test",p+"DB_NAME":"wokker_control_archive_fixture",
        p+"DB_MAJOR":str(major),p+"DB_CA_FILE":str(ca),p+"DB_CA_SHA256":hashlib.sha256(ca.read_bytes()).hexdigest(),
        **{p+"DB_"+name.upper()+"_SHA256":digest for name,digest in view_hashes.items()}}
    baseline=process("baseline",tmp_path)
    gateway=process("gateway",tmp_path,core_env)
    reader=None
    try:
        assert wait_core("baseline",baseline)=={"status":"ready"} and wait_core("gateway",gateway)=={"status":"ready"}
        reader=reader_process(reader_env);wait_reader(reader,sock)
        # Same socket file owner is not the trusted Core peer UID.
        subprocess.run(["sudo","-n","--","/usr/bin/setpriv","--reuid=65534","--regid="+str(os.getgid()),"--clear-groups",
            sys.executable,"-c",r"import socket,sys; s=socket.socket(socket.AF_UNIX);s.connect(sys.argv[1]);s.sendall(b'GET /readyz HTTP/1.1\r\nHost: wokker-internal\r\nConnection: close\r\n\r\n');assert b'403' in s.recv(256)",str(sock)],check=True)
        for who,login in (("owner","adm01"),("tu","tuu01"),("hr","hrr01"),("project","prj01"),("admin","net01"),("local","loc01")):
            h=context(login)
            filt={"from":"2090-01-02","to":"2090-01-02"}
            old=request("baseline",PATH,filt,headers=h)
            new=request("gateway",PATH,filt,headers=h)
            assert old==new
            assert {int(x["id"]) for x in new["items"]}==({ids["op"]} if who=="local" else {ids["op"],ids["guest"]})
            assert all("author" not in x for x in new["items"])
            assert all(v not in json.dumps(new) for v in ("Author-","SECRET-","guest_id","completed_by"))
            if who!="local":
                detail=request("gateway",DETAIL,{"id":ids["guest"]},headers=h)["report"]
                assert ("author" in detail)==(who in ("owner","hr","project"))
            if who=="tu":tu=h
        request("gateway",PATH,{},headers={**tu,"Origin":"https://other.invalid"},status=403)
        request("gateway",PATH,{},headers={**tu,"X-Wokker-Archive-Ticket":"forged"},status=403)
        request("gateway",PATH,{},headers={**tu,"X-Wokker-Control-Context":"wrong"},status=403)
        request("gateway",PATH,{},headers={**tu,"Authorization":"Bearer "+"x"*43},status=403)
        # Attestation rejects ACL drift after startup before returning data.
        with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
            cur.execute("GRANT SELECT(guest_id) ON public.control_checks TO wokker_control_archive_runtime")
        request("gateway",PATH,{},headers=tu,status=503)
        with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
            cur.execute("REVOKE SELECT(guest_id) ON public.control_checks FROM wokker_control_archive_runtime")
        assert request("gateway",PATH,{},headers=tu)==request("baseline",PATH,{},headers=tu)
        # Same shape but different reviewed logic must also fail closed.
        with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE wokker_control_archive_storage")
            cur.execute("CREATE OR REPLACE VIEW wokker_control_archive_v1.visible_checks WITH(security_barrier=true) AS SELECT * FROM ("+view_defs["visible_checks"].rstrip().rstrip(";")+ ") AS q WHERE false")
        request("gateway",PATH,{},headers=tu,status=503)
        with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE wokker_control_archive_storage")
            cur.execute("CREATE OR REPLACE VIEW wokker_control_archive_v1.visible_checks WITH(security_barrier=true) AS "+view_defs["visible_checks"])
        assert request("gateway",PATH,{},headers=tu)==request("baseline",PATH,{},headers=tu)
        stop(reader);assert not sock.exists()
        assert request("gateway","/readyz")=={"status":"ready"}
        assert request("gateway",DETAIL,{"id":ids["guest"]},headers=tu)["report"]
        request("gateway",PATH,{},headers=tu,status=503)
        assert request("baseline",PATH,{},headers=tu)["items"]
        refused=reader_process({**reader_env,p+"DB_CA_FILE":str(wrong),p+"DB_CA_SHA256":hashlib.sha256(wrong.read_bytes()).hexdigest()})
        assert refused.wait(timeout=30)==1
        refused=reader_process({**reader_env,p+"DB_HOST":"other-fixture.wokker.test",p+"DB_URL":READER.replace("pg-fixture","other-fixture")})
        assert refused.wait(timeout=30)==1
        refused=reader_process({**reader_env,p+"READER_ENABLED":"0"})
        assert refused.wait(timeout=10)==0
        reader=reader_process(reader_env);wait_reader(reader,sock)
        assert request("gateway",PATH,{},headers=tu)==request("baseline",PATH,{},headers=tu)
        request("gateway","/api/portal/logout",{},headers=tu)
        request("gateway",PATH,{},headers=tu,status=403)
        request("baseline",PATH,{},headers=tu,status=403)
        print("ACTUAL_CONTROL_PORTAL_PRIVATE_UID_TLS_VIEW_RESTART_AND_REVOCATION_OK")
    finally:
        if reader:stop(reader)
        stop(gateway);stop(baseline)
        subprocess.run(["sudo","-n","rm","-rf",str(shared)],check=True)


if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in ("operator","baseline","gateway"):raise RuntimeError("fixture required")
    child(sys.argv[1])
