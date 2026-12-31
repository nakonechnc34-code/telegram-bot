"""Disposable CI fixture; actual native portal TLS, #982 publisher, peer reader."""
from contextlib import closing
from datetime import datetime,timedelta,timezone
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import sys
import time
from uuid import uuid4

import psycopg2
from psycopg2.extensions import make_dsn

from deploy.current_sales_private import contract as c
from utils.modular_iiko_kernel import CLOCK,_normalize
from utils.modular_sales_kernel import _total

PG="/run/postgresql"
DB="wokker_iiko_kernel_fixture"
AUTH="sales_current_auth_fixture"
ADMIN="fixture_admin"
AR="pilot_auth"
PUB="wokker_iiko_qualification_publisher"
OWNER=99
KEY="fixture-Ю1"
HOST="wokkeruser.ru"
ORIGIN="https://"+HOST
LOGIN="/api/portal/mobile/login"
SESSION="/api/portal/session"
LOGOUT="/api/portal/logout"
ENTRY="/api/portal/closed/sales-current"
COOKIE="__Host-wokker_portal"
SOCK="/tmp/entry.sock"
K="wokker_iiko_kernel_lab."
P="wokker_iiko_publish_lab."


def need(ok):
    if not ok:raise RuntimeError("HOLD fixture")


def secret(name):
    v=(Path("/keys")/name).read_text()
    need(len(v)==64 and all(ch in "0123456789abcdef" for ch in v))
    return v


def connect(db,role=ADMIN,key="admin"):
    return psycopg2.connect(host=PG,user=role,dbname=db,password=secret(key),connect_timeout=3)


def sql(db,stmt,args=()):
    with closing(connect(db)) as conn,conn:
        with conn.cursor() as q:
            q.execute(stmt,args) if args else q.execute(stmt)
            return q.fetchall() if q.description else None


def write(name,obj):
    raw=c.canonical(obj)
    fd=os.open("/bindings/"+name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o400)
    with os.fdopen(fd,"wb") as w:
        w.write(raw);w.flush();os.fsync(w.fileno())
    # Fixture copies are readable via the shared 11002 group, no write.
    os.chmod("/bindings/"+name,0o440)
    return c.digest(raw)


def fixture_seed():
    need(os.environ.get("WOKKER_CURRENT_SALES_CI")=="1")
    os.environ["DATABASE_URL"]="unused"
    from utils.security import hash_password
    from publisher import Publisher,Pins,QUALIFIER,PATHS,canonical,digest,pairdays
    with closing(connect("postgres")) as conn:
        conn.autocommit=True
        with conn.cursor() as q:
            q.execute("SELECT current_user,current_database(),current_setting('server_version_num'),inet_server_addr()")
            need(q.fetchone()==(ADMIN,"postgres","170012",None))
            q.execute("CREATE ROLE auth_registry_owner NOLOGIN NOINHERIT")
            q.execute("CREATE ROLE pilot_auth LOGIN NOINHERIT PASSWORD %s",(secret("auth"),))
            q.execute("CREATE DATABASE sales_current_auth_fixture")
            q.execute("CREATE DATABASE wokker_iiko_kernel_fixture")
            q.execute("REVOKE ALL ON DATABASE postgres,template1,sales_current_auth_fixture,wokker_iiko_kernel_fixture FROM PUBLIC")
            q.execute("GRANT CONNECT ON DATABASE sales_current_auth_fixture TO pilot_auth")
            q.execute("ALTER ROLE pilot_auth IN DATABASE sales_current_auth_fixture SET search_path TO pilot,pg_catalog")
    with closing(connect(AUTH)) as conn,conn:
        with conn.cursor() as q:
            q.execute("""REVOKE ALL ON SCHEMA public FROM PUBLIC;
                CREATE SCHEMA protected_registry AUTHORIZATION auth_registry_owner;
                CREATE SCHEMA pilot AUTHORIZATION auth_registry_owner;
                SET ROLE auth_registry_owner;
                CREATE TABLE protected_registry.accounts(user_id bigint PRIMARY KEY,login text UNIQUE NOT NULL,position text,
                 is_super_admin bool,is_admin bool,is_fired bool,is_blocked bool,permissions jsonb,password_hash text);
                CREATE TABLE protected_registry.directory(key text COLLATE "C" PRIMARY KEY,name text,force_status text);""")
            for uid,login,pos,owner,fired,blocked in ((99,"lab99","Owner",True,False,False),
                        (98,"lab98","Other",True,False,False),(97,"lab97","тайный гость",False,False,False)):
                q.execute("INSERT INTO protected_registry.accounts VALUES(%s,%s,%s,%s,true,%s,%s,'{}',%s)",
                          (uid,login,pos,owner,fired,blocked,hash_password(secret("login"))))
            q.execute("INSERT INTO protected_registry.directory VALUES(%s,'Synthetic point','open'),('fixture-A1','Foreign','open'),('fixture-closed','Closed','closed')",(KEY,))
            q.execute("""CREATE VIEW pilot.users WITH(security_barrier=true) AS
                  SELECT user_id,login,position,is_super_admin,is_admin,is_fired,is_blocked,permissions,password_hash,
                    false AS lock_sentinel FROM protected_registry.accounts WHERE user_id=99;
                CREATE VIEW pilot.restaurants WITH(security_barrier=true) AS
                  SELECT key,name,force_status FROM protected_registry.directory;
                CREATE TABLE pilot.web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL CHECK(user_id=99),last_used_at timestamptz NOT NULL);
                GRANT USAGE ON SCHEMA pilot TO pilot_auth;
                GRANT SELECT ON pilot.users,pilot.restaurants,pilot.web_sessions TO pilot_auth;
                GRANT UPDATE(lock_sentinel) ON pilot.users TO pilot_auth;
                GRANT INSERT(token,user_id,last_used_at),UPDATE(last_used_at),DELETE ON pilot.web_sessions TO pilot_auth;
                RESET ROLE;""")
    # Exact #1002 fixture core SQL. Exact #982 publisher SQL with ONLY the
    # independently reviewed C-collation overlay in the fixture context.
    sql(DB,Path("/lab/kernel.sql").read_text())
    sql(DB,Path("/lab/publish.sql").read_text())
    sql(DB,"ALTER ROLE "+PUB+" PASSWORD %s",(secret("publisher"),))
    sql(DB,Path("/lab/deploy/current_sales_private/projection.sql").read_text())
    account,revision,department=str(uuid4()),str(uuid4()),str(uuid4())
    mapping=digest(b"independent synthetic exact directory mapping")
    identity=(account,revision,KEY,mapping)
    sql(DB,"INSERT INTO "+K+"account(account,revision,active) VALUES(%s,%s,true)",identity[:2])
    sql(DB,"INSERT INTO "+K+"plan(account,revision,restaurant,mapping,active) VALUES(%s,%s,%s,%s,true)",identity)
    sql(DB,"INSERT INTO "+P+"approved_scope VALUES(%s,%s,%s,%s,%s,true)",(*identity,department))
    # Independently supplied synthetic fixture candidate/ledger. This test
    # deliberately makes ZERO HTTP calls to provider; #982 separately proved
    # actual gated acquisition. Never claim these fixture receipts are actual.
    now=datetime.now(timezone.utc)
    days=pairdays(now)
    hour=max(0,now.astimezone(CLOCK).hour-1)
    payload,ph=_normalize([dict(hour=hour,payment="Synthetic cash",amount="100.00",hour_checks=5,hour_discount="4.00",payment_checks=3),
                          dict(hour=hour,payment="Synthetic card",amount="20.00",hour_checks=0,hour_discount="0.00",payment_checks=2)])
    arm=digest(b"synthetic arm")
    candidate=canonical(dict(format="STAGED_ONLY_NOT_PUBLISHED",arm_sha256=arm,account=account,revision=revision,
       restaurant=KEY,mapping=mapping,department=department,observed_at=now.isoformat(),
       days={d.isoformat():dict(rows=json.loads(payload),sha256=ph) for d in days}))
    gate=digest(b"synthetic independently supplied gate receipt")
    attempts=sorted([dict(request=str(uuid4()),owner=str(uuid4()),lane="sales",method=m,state="complete",limited_recorded=False)
                     for m in PATHS],key=lambda x:x["request"])
    ledger=canonical(dict(format="SYNTHETIC_INDEPENDENT_QUALIFICATION_LEDGER_V1",qualifier_sha=QUALIFIER,
       arm_sha256=arm,candidate_sha256=digest(candidate),gate_sha256=gate,gate_database_oid=42,account=account,revision=revision,
       finished_at=(now-timedelta(seconds=1)).isoformat(),active=True,owner_released=True,held=False,attempts=attempts,
       custody_evidence_sha256=digest(b"synthetic independent fixture evidence")))
    approved=datetime.now(timezone.utc)
    approval=canonical(dict(format="SYNTHETIC_PUBLICATION_APPROVAL_V1",qualifier_sha=QUALIFIER,
       candidate_sha256=digest(candidate),ledger_sha256=digest(ledger),arm_sha256=arm,account=account,revision=revision,
       restaurant=KEY,mapping=mapping,department=department,observed_at=now.isoformat(),
       day_digests={d.isoformat():ph for d in days},approved_at=approved.isoformat(),
       expires_at=(approved+timedelta(minutes=3)).isoformat(),approved=True,one_shot=True,
       evidence_sha256=digest(b"synthetic publication consent")))
    pins=Pins(digest(candidate),digest(ledger),digest(approval))
    pub=Publisher(lambda:connect(DB,PUB,"publisher"),fixture_only=True,enabled=True)
    need(pub.publish(candidate,ledger,approval,pins)=="QUALIFIED_FIXTURE_PUBLISHED")
    sql(DB,"ALTER ROLE "+PUB+" NOLOGIN")
    expiry=(now+timedelta(minutes=20)).isoformat()
    meta=(Path(PG)/".s.PGSQL.5432").lstat()
    oid=sql(DB,"SELECT oid::int8 FROM pg_database WHERE datname=current_database()")[0][0]
    company=digest(b"independent synthetic portal company to source account binding")
    source_receipt=dict(format="SYNTHETIC_CURRENT_SOURCE_RECEIPT_V1",source_kind=c.SOURCE_SYNTHETIC,
       company_binding_sha256=company,account=account,revision=revision,restaurant=KEY,mapping=mapping,
       department=department,candidate_sha256=pins.candidate,arm_sha256=arm,ledger_sha256=pins.ledger,
       approval_sha256=pins.approval,gate_sha256=gate,source_observed_at=now.isoformat(),
       source_finished_at=(now-timedelta(seconds=1)).isoformat(),dates=[d.isoformat() for d in days],
       qualifier_sha=QUALIFIER,source_evidence_sha256=digest(b"independent synthetic source custody"),
       actual_scope_verified=False,actual_single_collector_verified=False,actual_cutoff_verified=False,
       actual_publication_approved=False)
    source_proof=write("source.json",source_receipt)
    authority=write("authority.json",dict(format="SYNTHETIC_CURRENT_OWNER_RECEIPT_V1",principal=OWNER,
       company_binding_sha256=company,source_kind=c.SOURCE_SYNTHETIC,checked_at=approved.isoformat(),
       expires_at=expiry,issuer_evidence_sha256=digest(b"independent synthetic owner authority"),
       actual_current_owner_verified=False,actual_sales_permission_verified=False,native_session_required=True))
    ipc_sha=digest(secret("ipc").encode())
    reader=dict(format="PRIVATE_CURRENT_READER_V1",source_kind=c.SOURCE_SYNTHETIC,company_binding_sha256=company,
       source_proof_sha256=source_proof,ipc_key_sha256=ipc_sha,
       projection_view_sha256=digest(sql(DB,"SELECT pg_get_viewdef(\'wokker_sales_private.current_rows\'::regclass,true)")[0][0].encode()),
       account=account,revision=revision,restaurant=KEY,
       mapping=mapping,department=department,candidate_sha256=pins.candidate,arm_sha256=arm,
       ledger_sha256=pins.ledger,approval_sha256=pins.approval,gate_sha256=gate,source_observed_at=now.isoformat(),
       dates=[d.isoformat() for d in days],expires_at=expiry,day_pins={d.isoformat():dict(digest=ph,generation=1,
       content_candidate_sha256=pins.candidate) for d in days},channels={"Synthetic cash":"Касса","Synthetic card":"Киоск"},
       database=DB,database_oid=oid,socket_dir=PG,port=5432,device=meta.st_dev,inode=meta.st_ino,owner_uid=meta.st_uid)
    reader_pin=write("reader.json",reader)
    portal=dict(format="PRIVATE_CURRENT_PORTAL_V1",principal=OWNER,restaurant=KEY,reader_sha256=reader_pin,
       company_binding_sha256=company,owner_authority_sha256=authority,
       source_proof_sha256=source_proof,ipc_key_sha256=ipc_sha,source_kind=c.SOURCE_SYNTHETIC,
       dates=reader["dates"],expires_at=expiry)
    portal_pin=write("portal.json",portal)
    fake=dict(reader,source_kind=c.SOURCE_ACTUAL)
    fake_pin=write("fake-actual.json",fake)
    sql(DB,"""INSERT INTO wokker_sales_private.binding(binding_sha,company_sha,source_proof_sha,source_kind,
       account,revision,restaurant,mapping,department,candidate_sha,arm_sha,ledger_sha,approval_sha,gate_sha,observed_at,expires_at,active)
       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true)""",
       (reader_pin,company,source_proof,c.SOURCE_SYNTHETIC,*identity,department,pins.candidate,arm,pins.ledger,pins.approval,gate,now,expiry))
    print("SYNTHETIC_CURRENT_PUBLICATION_AND_BINDINGS_OK",flush=True)


def bindings(name):
    p=Path("/bindings")/name
    return str(p),c.digest(p.read_bytes())


async def portal_server():
    import asyncio
    from aiohttp import web
    from routes import portal_session as central
    from deploy.central_entry_off import gate
    from deploy.current_sales_private import route,mobile
    from routes import portal_sales
    from pathlib import Path
    import db
    b=c.load_portal(*bindings("portal.json"))
    # Test-only scheduling seam to exercise actual logout during the actual
    # IPC read; no route fulfillment, mock session or data.
    actual=route.ipc
    async def delayed(binding):
        result=await actual(binding)
        if Path("/tmp/race-arm").exists():
            Path("/tmp/race-ready").touch()
            async with asyncio.timeout(5):
                while not Path("/tmp/race-release").exists():await asyncio.sleep(.01)
        return result
    route.ipc=delayed
    @web.middleware
    async def boundary(request,handler):
        status=gate.boundary(request)
        return web.Response(status=status,headers=gate.HEADERS) if status else await handler(request)
    async def pools(app):
        await db.init_async_pool()
        try:yield
        finally:await db.close_async_pool();db.close_pool()
    app=web.Application(client_max_size=2048,middlewares=[boundary])
    app.cleanup_ctx.append(pools)
    central.register_portal_session_routes(app)
    frontend=Path("/lab/frontend")
    # Default native route inventory stays unchanged without any explicit
    # binding, even though the new files happen to exist in this image.
    normal=web.Application()
    portal_sales.register_sales(normal,frontend)
    need({r.resource.canonical for r in normal.router.routes()}=={
        "/portal-pilot/sales","/sales/mobile","/sales/mobile/manifest.webmanifest","/sales/mobile/app.js",
        "/sales/mobile/app.css","/sales/mobile/icon-192.png","/sales/mobile/icon-512.png",
        "/api/portal/sales/restaurants","/api/portal/sales/home-preview","/api/portal/sales/{operation}",
        "/api/sales/android-mobile/restaurants","/api/sales/android-mobile/{operation}"})
    mobile.mount(app,b)
    portal_sales.register_sales(app,frontend)
    # Exact original static portal module assets, not a new login shell.
    async def static(request):
        name=request.path[1:]
        mime="text/css" if name.endswith(".css") else "application/javascript"
        return web.Response(body=(frontend/name).read_bytes(),content_type=mime,headers=gate.HEADERS)
    app.router.add_get("/portal-module.css",static)
    app.router.add_get("/portal-module.js",static)
    mobile.verify_private_routes(app)
    need({r.resource.canonical for r in app.router.routes()}=={
        "/api/portal/mobile/login","/api/portal/login","/api/portal/session","/api/portal/logout",ENTRY,
        "/sales/mobile","/sales/mobile/manifest.webmanifest","/sales/mobile/app.js","/sales/mobile/app.css",
        "/sales/mobile/icon-192.png","/sales/mobile/icon-512.png","/portal-module.js","/portal-module.css"})
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/keys/tls.crt","/keys/tls.key")
    ctx.sni_callback=lambda sock,name,ctx:None if name==HOST else ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    try:
        site=web.UnixSite(runner,SOCK,ssl_context=ctx);await site.start()
        # Browser fixture only: opaque TLS bytes from private loopback to
        # exact Unix TLS listener. No public publish or TLS termination.
        async def bridge(r,w):
            up=None
            try:
                ur,up=await asyncio.open_unix_connection(SOCK)
                async def copy(a,b):
                    while True:
                        raw=await a.read(65536)
                        if not raw:return
                        b.write(raw);await b.drain()
                async with asyncio.timeout(60):await asyncio.gather(copy(r,up),copy(ur,w))
            except Exception:pass
            finally:
                for target in (w,up):
                    if target:
                        target.close()
                        try:await target.wait_closed()
                        except Exception:pass
        relay=await asyncio.start_server(bridge,"127.0.0.1",8443)
        print("PRIVATE_CURRENT_PORTAL_READY",flush=True)
        async with relay:await asyncio.Event().wait()
    finally:await runner.cleanup()


class Local(HTTPSConnection):
    def connect(self):
        raw=socket.socket(socket.AF_UNIX)
        try:
            raw.settimeout(self.timeout);raw.connect(SOCK)
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)
        except BaseException:raw.close();raise


def call(path,status,cookie=None,body=None,extra=(),host=HOST,origin=ORIGIN):
    h=ssl.create_default_context(cafile="/keys/tls.crt")
    conn=Local(HOST,context=h,timeout=10)
    try:
        get=path==SESSION
        conn.putrequest("GET" if get else "POST",path,skip_host=True)
        conn.putheader("Host",host)
        if origin:conn.putheader("Origin",origin)
        if cookie:conn.putheader("Cookie",COOKIE+"="+cookie)
        for k,v in extra:conn.putheader(k,v)
        raw=None if get else json.dumps(body if body is not None else {}).encode()
        if raw:
            conn.putheader("Content-Type","application/json");conn.putheader("Content-Length",str(len(raw)))
        conn.endheaders(raw);res=conn.getresponse();data=res.read(65537)
        need(res.status==status and len(data)<=65536)
        if path==ENTRY:
            need(res.headers["Cache-Control"]=="no-store" and not res.headers.get("Set-Cookie"))
            if status==200:return c.decode(data)
            need(not data)
        if path==LOGIN and status==200:
            jar=SimpleCookie()
            for value in res.headers.get_all("Set-Cookie"):jar.load(value)
            value=jar[COOKIE];need(value["secure"] and value["httponly"] and value["path"]=="/" and not value["domain"])
            return value.value
    finally:conn.close()


def assert_rehearsal(data,state="fresh"):
    need(data["source_kind"]==c.SOURCE_SYNTHETIC and data["restaurant"]==KEY and len(data["days"])==2)
    for d in data["days"]:
        need(d["freshness"]==state and d["live"] is None and d["last_good"] is None
             and d["completed_hours"] is None and d["rehearsal"]["turnover"]=="120.00")
    return data


def client(mode):
    p=Path("/tmp/fixture-cookie")
    if mode=="ipc-negative":
        b=c.load_portal(*bindings("portal.json"))
        def direct(value):
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(4);sock.connect(c.SOCK)
                sock.sendall(c.canonical(value)+b"\n")
                with sock.makefile("rb") as f:return f.readline(65537)
        good=c.signed(c.request_for(b,b.reader_sha),b)
        bad=dict(good,mac="0"*64)
        need(not direct(bad))
        reply=direct(good);need(bool(reply))
        result,_,_=c.verify_signed(c.decode(reply),b,good["nonce"])
        need(result["source_kind"]==c.SOURCE_SYNTHETIC)
        need(not direct(good))
        print("PRIVATE_IPC_HMAC_AND_REPLAY_DENIED_OK")
        return
    if mode=="warm":
        altered=c.decode(Path("/bindings/portal.json").read_bytes());altered["principal"]=98
        wrong=Path("/tmp/altered-owner.json");raw=c.canonical(altered)
        wrong.write_bytes(raw);wrong.chmod(0o600)
        try:
            try:c.load_portal(str(wrong),c.digest(raw))
            except ValueError:pass
            else:raise ValueError("unbound owner receipt accepted")
        finally:wrong.unlink()
        call(ENTRY,401)
        call(ENTRY,403,extra=(("Authorization","Bearer fixture"),))
        call(ENTRY,403,extra=(("X-Wokker-Portal","1"),))
        call(ENTRY,404,host="other.invalid")
        call("/api/sales/login",404)
        call(LOGIN,401,body={"login":"lab98","password":secret("login")})
        cookie=call(LOGIN,200,body={"login":"lab99","password":secret("login")})
        p.write_text(cookie);p.chmod(0o600)
        call(SESSION,200,cookie)
        call(ENTRY,400,cookie,body={"restaurant":"foreign"})
        call(ENTRY,403,cookie,origin="https://other.invalid")
        assert_rehearsal(call(ENTRY,200,cookie))
        print("NATIVE_MOBILE_CURRENT_ROUTE_REHEARSAL_NOT_LIVE_OK")
        return
    cookie=p.read_text()
    if mode in ("down","scope-denied","projection-hold"):
        call(SESSION,200,cookie)
        call(ENTRY,403 if mode=="scope-denied" else 503,cookie)
    elif mode=="stale":
        assert_rehearsal(call(ENTRY,200,cookie),"stale")
    elif mode=="up":
        call(SESSION,200,cookie);assert_rehearsal(call(ENTRY,200,cookie))
    elif mode=="race":
        from concurrent.futures import ThreadPoolExecutor
        Path("/tmp/race-arm").touch()
        with ThreadPoolExecutor(max_workers=1) as pool:
            result=pool.submit(call,ENTRY,401,cookie)
            for _ in range(100):
                if Path("/tmp/race-ready").exists():break
                time.sleep(.025)
            else:raise RuntimeError("HOLD race")
            call(LOGOUT,200,cookie);Path("/tmp/race-release").touch()
            result.result(timeout=8)
        call(SESSION,401,cookie);call(ENTRY,401,cookie)
        p.unlink()
        print("NATIVE_LOGOUT_INFLIGHT_REVOKED_OK")
    else:raise ValueError("fixture action")


def reader_acl():
    from deploy.current_sales_private import reader
    b=c.load_reader(*bindings("reader.json"))
    try:c.load_reader(*bindings("fake-actual.json"))
    except ValueError:pass
    else:raise ValueError("synthetic projection cannot be marked actual")
    altered=c.decode(Path("/bindings/reader.json").read_bytes());altered["restaurant"]="fixture-foreign"
    wrong=Path("/tmp/altered-source.json");raw=c.canonical(altered)
    wrong.write_bytes(raw);wrong.chmod(0o600)
    try:
        try:c.load_reader(str(wrong),c.digest(raw))
        except ValueError:pass
        else:raise ValueError("unbound source receipt accepted")
    finally:wrong.unlink()
    assert_rehearsal({k:v for k,v in reader.read(b).items() if k in ("source_kind","restaurant","days")})
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3);sock.connect(c.SOCK)
        try:
            sock.sendall(c.canonical(c.signed(c.request_for(b,b.sha),b))+b"\n")
            need(not sock.recv(1024))
        except (BrokenPipeError,ConnectionResetError):pass
    with closing(reader.connect(b)) as conn:
        conn.autocommit=True
        with conn.cursor() as q:
            q.execute("SET default_transaction_read_only=off")
            for stmt in ("SELECT * FROM "+K+"snapshot","SELECT * FROM "+P+"receipt",
                         "SELECT * FROM wokker_sales_private.binding","UPDATE "+K+"account SET held=false",
                         "CREATE TEMP TABLE illegal(i int)","SET ROLE "+PUB):
                try:q.execute(stmt)
                except psycopg2.errors.InsufficientPrivilege:pass
                else:raise RuntimeError("HOLD unexpected ACL")
    print("PEER_READER_EXACT_PROJECTION_ONLY_ACL_OK")


def main():
    need(os.environ.get("WOKKER_CURRENT_SALES_CI")=="1")
    os.environ.update(ADMIN_PASSWORD="unused-fixture-only",RUN_MIGRATIONS="false")
    if sys.argv[1:]==["seed"]:fixture_seed()
    elif sys.argv[1:]==["portal"]:
        os.environ.update(DATABASE_URL=f"postgresql://{AR}:{secret('auth')}@/{AUTH}?host={PG}",
          WOKKER_PORTAL_SESSION_SECRET=secret("session"),WOKKER_PORTAL_PILOT="1",WOKKER_PORTAL_PRIMARY="1",
          WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN="0")
        import asyncio
        asyncio.run(portal_server())
    elif sys.argv[1:]==["reader-acl"]:reader_acl()
    elif len(sys.argv)==3 and sys.argv[1]=="client":client(sys.argv[2])
    else:raise SystemExit("OFF")


if __name__=="__main__":main()
