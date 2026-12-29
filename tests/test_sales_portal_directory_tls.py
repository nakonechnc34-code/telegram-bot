"""Actual browser portal auth + private UID-bound reader + disposable PG16/17 TLS."""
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

MARKER="SALES_PORTAL_DIRECTORY_TLS_FIXTURE"
ROOT=Path(__file__).resolve().parents[1]
BASE="127.0.0.1:5432/wokker_sales_portal_directory_fixture"
ADMIN="postgresql://wokker_fixture_admin:fixture_admin_only@"+BASE
OPERATOR="postgresql://wokker_fixture_operator:fixture_operator_only@"+BASE
CORE="postgresql://wokker_fixture_core:fixture_core_only@"+BASE
READER="postgresql://wokker_sales_portal_directory_runtime:fixture_reader_only@pg-fixture.wokker.test:5432/wokker_sales_portal_directory_fixture?sslmode=verify-full"
PATH="/api/sales/restaurants"
ROUTE={"baseline":18097,"gateway":18096}
LOGIN_PASSWORD="synthetic_app_fixture_only"


def guard(mode):
    expected=OPERATOR if mode=="operator" else CORE
    if (os.getenv(MARKER)!="1" or os.getenv("DATABASE_URL")!=expected or (ROOT/".env").exists()
        or os.getenv("RUN_MIGRATIONS")!=("true" if mode=="operator" else "false")):
        raise RuntimeError("isolated Sales fixture required")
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
    args.extend([sys.executable,"-m","scripts.sales_portal_directory_reader"])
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
    headers={"Host":"wokkeruser.ru","Origin":"https://wokkeruser.ru","Sec-Fetch-Site":"same-origin"}
    body, result=request("baseline","/api/portal/login",{"login":login,"password":LOGIN_PASSWORD},
                         headers=headers,extra=True)
    assert json.loads(body)["ok"]
    cookie=SimpleCookie()
    for val in result.get_all("Set-Cookie",[]):cookie.load(val)
    headers.update({"Cookie":"__Host-wokker_portal="+cookie["__Host-wokker_portal"].value,
                    "X-Wokker-Portal":"sales"})
    return headers


def test_private_current_directory_actual_portal_and_tls(tmp_path):
    if os.getenv(MARKER)!="1":pytest.skip("disposable PostgreSQL only")
    if os.getenv("DATABASE_URL")!=CORE:pytest.fail("unexpected database target")
    major=int(os.environ["SALES_PORTAL_TLS_MAJOR"])
    with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
        cur.execute("SELECT current_database(),current_user::text,current_setting('server_version_num')::integer/10000")
        assert cur.fetchone()==("wokker_sales_portal_directory_fixture","wokker_fixture_admin",major)
        for role,pw in (("operator","fixture_operator_only"),("core","fixture_core_only")):
            cur.execute("CREATE ROLE wokker_fixture_"+role+" LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT",(pw,))
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cur.execute("REVOKE TEMP ON DATABASE wokker_sales_portal_directory_fixture FROM PUBLIC")
        cur.execute("GRANT USAGE,CREATE ON SCHEMA public TO wokker_fixture_operator")
        cur.execute("GRANT USAGE ON SCHEMA public TO wokker_fixture_core")
    assert process("operator",tmp_path).wait(timeout=100)==0
    with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
        cur.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
        cur.execute("GRANT SELECT ON users,restaurants,control_guest_identity_history,sales_sessions,sales_records,web_sessions TO wokker_fixture_core")
        cur.execute("GRANT SELECT(restaurant_key,window_text) ON procurement_receiving TO wokker_fixture_core")
        cur.execute("GRANT UPDATE(last_used_at) ON web_sessions TO wokker_fixture_core")
        cur.execute("GRANT UPDATE(last_seen_at) ON users TO wokker_fixture_core")
        cur.execute("GRANT INSERT,DELETE ON web_sessions TO wokker_fixture_core")
        cur.execute("SELECT user_id,password_hash FROM users WHERE login='adm01'")
        owner,pw=cur.fetchone()
        cur.execute("""INSERT INTO users(user_id,full_name,login,password_hash,position,is_admin,permissions)
            VALUES(989100,'Fixture TU','tuu01',%s,'Территориальный управляющий',true,'{"sales_access":true}'),
                  (989101,'SECRET-GUEST-NAME','gst01',%s,'Тайный гость',false,'{}'),
                  (989102,'Fixture Employee','emp01',%s,'Сотрудник',false,'{}')""",(pw,pw,pw))
        cur.execute("""INSERT INTO restaurants(key,name,address,force_status,territory_manager_id,sort)
            VALUES('fixture_tu','Fixture TU','A','open',989100,1),
                  ('fixture_closed','Fixture Closed','C','closed',989100,2),
                  ('office','Офис','O','open',989100,3),
                  ('fixture_guest','Fixture Guest Manager','G','open',989101,4),
                  ('fixture_other','Fixture Other','B','open',%s,5)""",(owner,))
        cur.execute("INSERT INTO sales_sessions(token_hash,user_id) VALUES(%s,989100),(%s,989101)",(hashlib.sha256(b't'*43).hexdigest(),hashlib.sha256(b'g'*43).hexdigest()))
    with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
        cur.execute((ROOT/"docs/sql/sales-portal-directory-projection-review-only.sql").read_text())
        cur.execute("ALTER ROLE wokker_sales_portal_directory_runtime LOGIN PASSWORD 'fixture_reader_only'")
        cur.execute("ALTER ROLE wokker_sales_portal_directory_runtime SET default_transaction_read_only=on")
        cur.execute("SET search_path=pg_catalog")
        cur.execute("SHOW search_path");assert cur.fetchone()==("pg_catalog",)
        cur.execute("""SELECT c.relname,pg_get_viewdef(c.oid,false) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='wokker_sales_portal_directory_v1' ORDER BY c.relname""")
        view_hashes={name:hashlib.sha256(defn.encode()).hexdigest() for name,defn in cur.fetchall()}
        print("SALES_PORTAL_VIEW_HASHES",major,view_hashes,flush=True)
    ca_file=os.environ["SALES_PORTAL_TLS_CA"]
    with psycopg2.connect(READER,sslrootcert=ca_file) as conn,conn.cursor() as cur:
        cur.execute("""SELECT has_table_privilege('public.users','SELECT'),
            has_column_privilege('public.users','full_name','SELECT'),
            has_column_privilege('public.users','password_hash','SELECT'),
            has_table_privilege('public.sales_sessions','SELECT'),
            has_table_privilege('public.sales_records','SELECT'),
            has_table_privilege('wokker_sales_portal_directory_v1.visible_restaurants','INSERT,UPDATE,DELETE')""")
        assert cur.fetchone()==(False,)*6
        cur.execute("SET LOCAL search_path=pg_catalog")
        cur.execute("""SELECT c.relname,pg_get_viewdef(c.oid,false) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='wokker_sales_portal_directory_v1' ORDER BY c.relname""")
        assert {name:hashlib.sha256(d.encode()).hexdigest() for name,d in cur.fetchall()}==view_hashes
        cur.execute("SELECT key,territory_manager_id,territory_manager_name FROM wokker_sales_portal_directory_v1.visible_restaurants WHERE key LIKE 'fixture_%' ORDER BY key")
        rows=cur.fetchall()
        assert rows[0]==("fixture_guest",None,None)
        assert [x[0] for x in rows]==["fixture_guest","fixture_other","fixture_tu"]
    from utils import sales_portal_directory_db as db_config
    assert tuple(sorted(view_hashes.items()))==db_config.REVIEWED_VIEW_HASHES
    shared=Path(tempfile.mkdtemp(prefix="wokker-sp-",dir="/tmp"));shared.chmod(0o755)
    ipc=shared/"ipc";ipc.mkdir()
    subprocess.run(["sudo","-n","chown","65534:"+str(os.getgid()),str(ipc)],check=True)
    subprocess.run(["sudo","-n","chmod","2750",str(ipc)],check=True)
    sock=ipc/"sales-portal-directory.sock"
    key=Ed25519PrivateKey.generate()
    private=shared/"signer";private.write_bytes(key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()));private.chmod(0o600)
    public=shared/"verifier";public.write_bytes(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw));public.chmod(0o644)
    ca=shared/"ca.crt";shutil.copyfile(ca_file,ca);ca.chmod(0o644)
    wrong=shared/"wrong.crt";shutil.copyfile(os.environ["SALES_PORTAL_TLS_WRONG_CA"],wrong);wrong.chmod(0o644)
    p="WOKKER_SALES_PORTAL_DIRECTORY_"
    common={p+"CORE_UID":str(os.getuid()),p+"READER_UID":"65534",p+"SOCKET_GID":str(os.getgid()),
            p+"SOCKET":str(sock),p+"PUBLIC_KEY_SHA256":hashlib.sha256(public.read_bytes()).hexdigest()}
    core_env={**common,p+"CORE_ENABLED":"1",p+"PRIVATE_KEY_FILE":str(private)}
    reader_env={**common,p+"READER_ENABLED":"1",p+"PUBLIC_KEY_FILE":str(public),"RUN_MIGRATIONS":"false",
        p+"DB_URL":READER,p+"DB_HOST":"pg-fixture.wokker.test",p+"DB_NAME":"wokker_sales_portal_directory_fixture",
        p+"DB_MAJOR":str(major),p+"DB_CA_FILE":str(ca),p+"DB_CA_SHA256":hashlib.sha256(ca.read_bytes()).hexdigest(),
        p+"DB_VISIBLE_RESTAURANTS_SHA256":view_hashes["visible_restaurants"]}
    baseline=process("baseline",tmp_path);gateway=reader=None
    try:
        assert wait_core("baseline",baseline)=={"status":"ready"}
        gateway=process("gateway",tmp_path,core_env)
        assert wait_core("gateway",gateway)=={"status":"ready"}
        owner_headers=context("adm01");tu_headers=context("tuu01")
        body={"directory_only":True}
        original=request("baseline",PATH,body,headers=owner_headers)
        original_tu=request("baseline",PATH,body,headers=tu_headers)
        assert [x["key"] for x in original_tu["data"]]==["fixture_tu"]
        guest_manager=next(x for x in original["data"] if x["key"]=="fixture_guest")
        assert guest_manager["territory_manager_id"] is None and guest_manager["territory_manager_name"] is None
        request("gateway",PATH,body,headers=owner_headers,status=503)
        # Exact nonselected historical/metrics and legacy paths still use Core,
        # even while reader unavailable.
        for data in ({"directory_only":True,"date_from":"2020-01-01","date_to":"2020-01-02"},{"directory_only":False}):
            assert request("gateway",PATH,data,headers=tu_headers)==request("baseline",PATH,data,headers=tu_headers)
        legacy={"Authorization":"Bearer "+"t"*43}
        assert request("gateway",PATH,body,headers=legacy)==original_tu
        request("gateway",PATH,body,headers={"Authorization":"Bearer "+"g"*43},status=403)
        request("gateway",PATH,body,headers=context("emp01"),status=403)
        reader=reader_process(reader_env);wait_reader(reader,sock)
        assert request("gateway",PATH,body,headers=owner_headers)==original
        assert request("gateway",PATH,body,headers=tu_headers)==original_tu
        with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
            cur.execute("UPDATE web_sessions SET last_used_at=NOW()-INTERVAL '1 minute' WHERE user_id=989100")
            cur.execute("SELECT max(last_used_at) FROM web_sessions WHERE user_id=989100");old=cur.fetchone()[0]
        assert request("gateway",PATH,body,headers=tu_headers)==original_tu
        with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
            cur.execute("SELECT max(last_used_at) FROM web_sessions WHERE user_id=989100");assert cur.fetchone()[0]>old
        request("gateway",PATH,body,headers={**tu_headers,"Origin":"https://invalid.test"},status=401)
        request("gateway",PATH,body,headers={**tu_headers,"X-Wokker-Sales-Directory-Ticket":"forged"},status=403)
        request("gateway",PATH,body,headers={**tu_headers,"Authorization":"Bearer "+"t"*43},status=403)
        # Socket exists and wrong UID (the reader itself) cannot challenge.
        out=subprocess.check_output(["sudo","-n","--","/usr/bin/setpriv","--reuid=65534","--regid="+str(os.getgid()),"--clear-groups",
            "/usr/bin/curl","-sS","--unix-socket",str(sock),"-X","POST","-o","/dev/null","-w","%{http_code}","http://wokker-internal/challenge"],text=True)
        assert out=="403"
        # Same actual Core UID with a fixture-generated signing key still needs
        # exact request-bound proof. Public clients never see this socket.
        from aiohttp import ClientSession,UnixConnector
        from utils import sales_portal_directory_bridge as protocol
        raw=b'{"directory_only":true}'
        async def socket_request(path,raw=None,headers=None,status=200):
            async with ClientSession(connector=UnixConnector(path=str(sock))) as client:
                async with client.post("http://wokker-internal"+path,data=raw,headers=headers) as response:
                    assert response.status==status
                    return await response.json()
        challenge=asyncio.run(socket_request("/challenge"))
        ticket=protocol.make_ticket(key,challenge,["fixture_tu"],raw)
        h={protocol.TICKET:ticket,"Content-Type":"application/json"}
        asyncio.run(socket_request(PATH,b'{"directory_only": true}',h,403))
        assert asyncio.run(socket_request(PATH,raw,h))==original_tu
        asyncio.run(socket_request(PATH,raw,h,403))
        stale=protocol.make_ticket(key,asyncio.run(socket_request("/challenge")),["fixture_tu"],raw)
        # Drift in actual PG grants is rejected by selected route, not retried.
        with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
            cur.execute("GRANT SELECT(user_id) ON users TO wokker_sales_portal_directory_runtime")
        request("gateway",PATH,body,headers=owner_headers,status=503)
        assert request("baseline",PATH,body,headers=owner_headers)==original
        with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
            cur.execute("REVOKE SELECT(user_id) ON users FROM wokker_sales_portal_directory_runtime")
        assert request("gateway",PATH,body,headers=owner_headers)==original
        with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
            cur.execute("ALTER VIEW wokker_sales_portal_directory_v1.visible_restaurants SET (security_barrier=false)")
        request("gateway",PATH,body,headers=owner_headers,status=503)
        with psycopg2.connect(ADMIN) as conn,conn.cursor() as cur:
            cur.execute("ALTER VIEW wokker_sales_portal_directory_v1.visible_restaurants SET (security_barrier=true)")
        assert request("gateway",PATH,body,headers=owner_headers)==original
        stop(reader);reader=None
        assert request("gateway","/readyz")=={"status":"ready"}
        request("gateway",PATH,body,headers=owner_headers,status=503)
        assert request("gateway",PATH,{"directory_only":False},headers=owner_headers)==request("baseline",PATH,{"directory_only":False},headers=owner_headers)
        reader=reader_process(reader_env);wait_reader(reader,sock)
        asyncio.run(socket_request(PATH,raw,{protocol.TICKET:stale,"Content-Type":"application/json"},403))
        assert request("gateway",PATH,body,headers=tu_headers)==original_tu
        request("baseline","/api/portal/logout",{},headers=tu_headers)
        request("gateway",PATH,body,headers=tu_headers,status=401)
        tu_headers=context("tuu01")
        with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
            cur.execute("UPDATE users SET permissions='{}' WHERE user_id=989100")
        request("gateway",PATH,body,headers=tu_headers,status=403)
        request("baseline",PATH,body,headers=tu_headers,status=403)
        with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
            cur.execute("UPDATE users SET permissions='{\"sales_access\":true}' WHERE user_id=989100")
            cur.execute("UPDATE web_sessions SET last_used_at=NOW()-INTERVAL '31 days' WHERE user_id=989100")
        request("gateway",PATH,body,headers=tu_headers,status=401)
        tu_headers=context("tuu01")
        with psycopg2.connect(OPERATOR) as conn,conn.cursor() as cur:
            cur.execute("UPDATE users SET is_fired=true WHERE user_id=989100")
        request("gateway",PATH,body,headers=tu_headers,status=401)
        stop(reader);reader=None
        for changes in ({p+"DB_CA_FILE":str(wrong),p+"DB_CA_SHA256":hashlib.sha256(wrong.read_bytes()).hexdigest()},
                        {p+"DB_URL":READER.replace("pg-fixture","other-fixture"),p+"DB_HOST":"other-fixture.wokker.test"}):
            bad=reader_process({**reader_env,**changes})
            assert bad.wait(timeout=15)!=0
            assert not sock.exists()
        off=reader_process({**reader_env,p+"READER_ENABLED":"0"})
        assert off.wait(timeout=15)==0 and not sock.exists()
    finally:
        if reader:stop(reader)
        if gateway:stop(gateway)
        stop(baseline)
        subprocess.run(["sudo","-n","rm","-rf",str(shared)],check=True)


if __name__=="__main__":
    child(sys.argv[1])
