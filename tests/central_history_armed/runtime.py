"""Private short-lived operator auth + archive reader. No source socket, old
password verifier, old session, actual portal credentials or public listener.
"""
import asyncio
from contextlib import closing
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
import getpass
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import logging
import os
from pathlib import Path
import re
import socket
import ssl
import struct
import sys
import warnings

import asyncpg
from aiohttp import web
import psycopg2
from psycopg2 import sql

PG="/var/run/postgresql"
AUTH="sales_archive_auth_pilot"
PROJECTION="sales_history_projection"
AP="pilot_auth"
RP="sales_history_reader"
WP="sales_archive_pilot_writer"
HOST="wokkeruser.ru"
ORIGIN="https://"+HOST
LOGIN="/api/portal/login"
SESSION="/api/portal/session"
LOGOUT="/api/portal/logout"
ENTRY="/api/portal/closed/sales-archive"
COOKIE="__Host-wokker_portal"
SOCK="/reader/day.sock"
PROOF="HISTORICAL_FILE_GROUP_MATCH_ONLY"
TEMP_LOGIN="plt99"


def need(ok):
    if not ok:
        raise ValueError("HOLD")


def pairs(items):
    result={}
    for k,v in items:
        need(k not in result);result[k]=v
    return result


def secret(name):
    v=(Path("/keys")/name).read_text().strip()
    need(bool(re.fullmatch(r"[a-f0-9]{64}",v)))
    return v


def binding(reader=False):
    keys={"kind","key","day","revision","deadline"}
    if not reader:
        keys|={"principal","amount"}
    b=json.loads(Path("/keys/binding").read_text(),object_pairs_hook=pairs)
    need(type(b) is dict and set(b)==keys and b["kind"] in ("armed","synthetic")
         and type(b["key"]) is str and 0<len(b["key"])<=150 and b["key"].isprintable()
         and b["key"]==b["key"].strip() and b["key"].casefold()!="office"
         and type(b["revision"]) is str and re.fullmatch(r"[a-f0-9]{64}",b["revision"]))
    b["day"]=date.fromisoformat(b["day"])
    b["deadline"]=datetime.fromisoformat(b["deadline"])
    need(b["deadline"].tzinfo is not None and datetime.now(timezone.utc)<b["deadline"]<=datetime.now(timezone.utc)+timedelta(minutes=30))
    if not reader:
        need(type(b["principal"]) is int and 0<b["principal"]<2**63)
        b["amount"]=Decimal(b["amount"])
        need(b["amount"].is_finite() and b["amount"]>0)
    if b["kind"]=="synthetic":
        need(b["key"]=="тест-А" and b["day"]==date(2001,1,1))
        if not reader:
            need(b["principal"]==99 and b["amount"]==Decimal("100.10"))
    return b


def fresh(b):
    return datetime.now(timezone.utc)<b["deadline"]


def password(b,confirm=False):
    # Owner must physically type NEW temporary pilot password at a trusted
    # TTY. Never accept actual password from env, file, argv or piped stdin.
    need(sys.stdin.isatty())
    tty=os.open("/dev/tty",os.O_RDWR|os.O_NOCTTY)
    try:need(os.isatty(tty))
    finally:os.close(tty)
    with warnings.catch_warnings():
        warnings.simplefilter("error",getpass.GetPassWarning)
        first=getpass.getpass("Новый временный пароль пилота: " if confirm else "Временный пароль пилота: ")
        need(16<=len(first)<=128 and not first.isspace())
        if confirm:
            need(first==getpass.getpass("Повторите новый пароль: "))
    return first


def connect(role,dbname,key):
    return psycopg2.connect(host=PG,user=role,dbname=dbname,password=secret(key),connect_timeout=5)


def denied(c,statement,states=("42501",)):
    try:
        with c,c.cursor() as q:
            q.execute(statement)
    except psycopg2.Error as exc:
        need(exc.pgcode in states)
    else:
        raise ValueError("HOLD unexpected grant")


def denied_db(role,key,name):
    try:
        c=connect(role,name,key)
    except psycopg2.Error as exc:
        need("permission denied for database" in str(exc))
    else:
        c.close()
        raise ValueError("HOLD cross database")


def seed():
    b=binding()
    os.environ["DATABASE_URL"]="unused"
    from utils.security import hash_password
    verifier=hash_password(password(b,confirm=True))
    c=connect("pilot_admin","postgres","admin")
    try:
        c.autocommit=True
        with c.cursor() as q:
            q.execute("SELECT current_database(),current_user,current_setting('server_version_num')::int/10000,current_setting('listen_addresses')")
            need(q.fetchone()==("postgres","pilot_admin",17,""))
            for role,key in ((AP,"auth"),(RP,"reader"),(WP,"writer")):
                q.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD %s").format(sql.Identifier(role)),(secret(key),))
            q.execute("CREATE ROLE auth_registry_owner NOLOGIN NOINHERIT; CREATE ROLE sales_history_owner NOLOGIN NOINHERIT")
            q.execute("ALTER ROLE sales_history_reader SET default_transaction_read_only TO on")
            q.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(AUTH)))
            q.execute("CREATE DATABASE sales_history_projection")
            q.execute("REVOKE ALL ON DATABASE postgres,template1,sales_archive_auth_pilot,sales_history_projection FROM PUBLIC")
            q.execute("GRANT CONNECT ON DATABASE sales_archive_auth_pilot TO pilot_auth")
            q.execute("GRANT CONNECT ON DATABASE sales_history_projection TO sales_history_reader,sales_archive_pilot_writer")
            q.execute("ALTER ROLE pilot_auth IN DATABASE sales_archive_auth_pilot SET search_path TO pilot,pg_catalog")
    finally:
        c.close()
    with closing(connect("pilot_admin",AUTH,"admin")) as c, c:
        with c.cursor() as q:
            q.execute("""REVOKE ALL ON SCHEMA public FROM PUBLIC;
                 CREATE SCHEMA protected_registry AUTHORIZATION auth_registry_owner;
                 CREATE SCHEMA pilot AUTHORIZATION auth_registry_owner;
                 SET ROLE auth_registry_owner;
                 CREATE TABLE protected_registry.accounts(user_id bigint PRIMARY KEY,login text UNIQUE NOT NULL,position text,
                 is_super_admin bool,is_admin bool,is_fired bool,permissions jsonb,password_hash text);
                 CREATE TABLE protected_registry.directory(key text PRIMARY KEY,name text,force_status text);""")
            # Represents one expressly approved local pilot principal only.
            # No restored user table, login or verifier is copied here.
            q.execute("INSERT INTO protected_registry.accounts VALUES(%s,%s,'Owner',true,true,false,'{}',%s)",
                      (b["principal"],TEMP_LOGIN,verifier))
            del verifier
            q.execute("INSERT INTO protected_registry.directory VALUES(%s,'Approved archive point','open')",(b["key"],))
            q.execute(sql.SQL("""CREATE VIEW pilot.users WITH (security_barrier=true) AS
              SELECT user_id,login,position,is_super_admin,is_admin,is_fired,permissions,password_hash,false AS lock_sentinel
              FROM protected_registry.accounts WHERE user_id={};
              CREATE VIEW pilot.restaurants WITH (security_barrier=true) AS
              SELECT key,name,force_status FROM protected_registry.directory WHERE key={};
              CREATE TABLE pilot.web_sessions(token text PRIMARY KEY,user_id bigint NOT NULL CHECK(user_id={}),
                   last_used_at timestamptz NOT NULL);
              GRANT USAGE ON SCHEMA pilot TO pilot_auth;
              GRANT SELECT ON pilot.users,pilot.restaurants,pilot.web_sessions TO pilot_auth;
              GRANT UPDATE(lock_sentinel) ON pilot.users TO pilot_auth;
              GRANT INSERT(token,user_id,last_used_at),UPDATE(last_used_at),DELETE ON pilot.web_sessions TO pilot_auth;
              RESET ROLE;""").format(sql.Literal(b["principal"]),sql.Literal(b["key"]),sql.Literal(b["principal"])))
            q.execute("SELECT count(*) FROM pilot.web_sessions");need(q.fetchone()==(0,))
    with closing(connect("pilot_admin",PROJECTION,"admin")) as c, c:
        with c.cursor() as q:
            q.execute(sql.SQL("""REVOKE ALL ON SCHEMA public FROM PUBLIC;
              CREATE SCHEMA pilot AUTHORIZATION sales_history_owner; SET ROLE sales_history_owner;
              CREATE TABLE pilot.snap(restaurant_key text NOT NULL,day date NOT NULL,turnover numeric NOT NULL,
                revision text NOT NULL,complete bool NOT NULL,proof_kind text NOT NULL,PRIMARY KEY(restaurant_key,day),
                CHECK(restaurant_key={} AND day={} AND turnover={} AND revision={} AND complete
                  AND proof_kind='HISTORICAL_FILE_GROUP_MATCH_ONLY'));
              CREATE VIEW pilot.daily WITH (security_barrier=true) AS
              SELECT restaurant_key,day,turnover,revision,complete FROM pilot.snap
              WHERE restaurant_key={} AND day={} AND revision={} AND proof_kind='HISTORICAL_FILE_GROUP_MATCH_ONLY'
              AND SESSION_USER='sales_history_reader';
              GRANT USAGE ON SCHEMA pilot TO sales_archive_pilot_writer,sales_history_reader;
              GRANT INSERT(restaurant_key,day,turnover,revision,complete,proof_kind) ON pilot.snap TO sales_archive_pilot_writer;
              GRANT SELECT ON pilot.daily TO sales_history_reader; RESET ROLE;""").format(
              *(sql.Literal(x) for x in (b["key"],b["day"],b["amount"],b["revision"],b["key"],b["day"],b["revision"]))))
    denied_db(WP,"writer",AUTH);denied_db(WP,"writer","postgres")
    with closing(connect(WP,PROJECTION,"writer")) as c:
        if b["kind"]=="synthetic":
            for changed in ((b["key"],b["day"],b["amount"],"b"*64,PROOF),
                            ("foreign",b["day"],b["amount"],b["revision"],PROOF),
                            (b["key"],date(2001,1,2),b["amount"],b["revision"],PROOF),
                            (b["key"],b["day"],b["amount"],b["revision"],"IIKO_CERTIFIED")):
                try:
                    with c,c.cursor() as q:
                        q.execute("INSERT INTO pilot.snap VALUES(%s,%s,%s,%s,true,%s)",changed)
                except psycopg2.Error as exc:
                    need(exc.pgcode=="23514")
                else:
                    raise ValueError("HOLD unexpected writer row")
        with c,c.cursor() as q:
            q.execute("""SELECT current_user='sales_archive_pilot_writer' AND session_user=current_user
              AND inet_server_addr() IS NULL AND has_any_column_privilege('pilot.snap','INSERT')
              AND NOT has_any_column_privilege('pilot.snap','SELECT,UPDATE,REFERENCES')
              AND NOT has_table_privilege('pilot.snap','DELETE,TRUNCATE,TRIGGER')
              AND NOT has_schema_privilege('pilot','CREATE') AND NOT has_database_privilege(current_database(),'CREATE,TEMP')""")
            need(q.fetchone()==(True,))
            q.execute("INSERT INTO pilot.snap VALUES(%s,%s,%s,%s,true,%s)",(b["key"],b["day"],b["amount"],b["revision"],PROOF))
    with connect("pilot_admin",PROJECTION,"admin") as c:
        with c.cursor() as q:
            q.execute("""REVOKE INSERT(restaurant_key,day,turnover,revision,complete,proof_kind) ON pilot.snap FROM sales_archive_pilot_writer;
              ALTER ROLE sales_archive_pilot_writer NOLOGIN;
              REVOKE CONNECT ON DATABASE sales_history_projection FROM sales_archive_pilot_writer;
              SELECT NOT has_any_column_privilege('sales_archive_pilot_writer','pilot.snap','INSERT')""")
            need(q.fetchone()==(True,))
    need(fresh(b))
    print("PILOT_LOCAL_AUTH_AND_SINGLE_USE_PROJECTION_OK",flush=True)


def attest_auth(b):
    denied_db(AP,"auth",PROJECTION);denied_db(AP,"auth","postgres")
    c=connect(AP,AUTH,"auth")
    try:
        with c,c.cursor() as q:
            q.execute("""SELECT current_user='pilot_auth' AND current_database()='sales_archive_auth_pilot'
              AND inet_server_addr() IS NULL AND count(*)=1 AND bool_and(user_id=%s)
              FROM pilot.users""",(b["principal"],));need(q.fetchone()==(True,))
            q.execute("SELECT count(*)=1 AND bool_and(key=%s) FROM pilot.restaurants",(b["key"],));need(q.fetchone()==(True,))
            q.execute("""SELECT NOT has_schema_privilege('protected_registry','USAGE')
              AND NOT has_schema_privilege('pilot','CREATE')
              AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
              AND NOT has_table_privilege('pilot.users','INSERT,DELETE,TRUNCATE')
              AND NOT has_column_privilege('pilot.users','password_hash','UPDATE')
              AND NOT has_column_privilege('pilot.users','is_super_admin','UPDATE')
              AND has_column_privilege('pilot.users','lock_sentinel','UPDATE')
              AND NOT EXISTS(SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=current_user)""")
            need(q.fetchone()==(True,))
            q.execute("SELECT user_id FROM users WHERE user_id=%s FOR UPDATE",(b["principal"],));need(q.fetchone()==(b["principal"],))
        for statement in ("SELECT * FROM protected_registry.accounts","UPDATE users SET is_super_admin=false",
                         "UPDATE users SET password_hash='invalid'","CREATE TEMP TABLE forbidden(n int)"):
            denied(c,statement)
        denied(c,"UPDATE users SET lock_sentinel=true",("0A000","55000","42501"))
    finally:
        c.close()


def peer_uid(sock):
    return struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]


async def reader_server():
    b=binding(reader=True)
    denied_db(RP,"reader",AUTH);denied_db(RP,"reader","postgres")
    c=connect(RP,PROJECTION,"reader")
    try:
        with c,c.cursor() as q:
            q.execute("SET LOCAL transaction_read_only=off")
            try:
                q.execute("SELECT * FROM pilot.snap")
            except psycopg2.Error as exc:
                need(exc.pgcode=="42501")
            else:
                raise ValueError("HOLD base grant")
    finally:
        c.close()
    conn=await asyncpg.connect(host=PG,user=RP,password=secret("reader"),database=PROJECTION,timeout=5,command_timeout=5)
    attest=Path("/lab/deploy/sales_history_pilot_off/attest.sql").read_text()
    async with conn.transaction(isolation="repeatable_read",readonly=True):
        need(await conn.fetchval(attest[attest.index("WITH identity AS"):attest.index("ROLLBACK;")]) is True)
        need(await conn.fetchval("SELECT count(*) FROM pilot.daily")==1)
    async def handle(r,w):
        try:
            if not fresh(b) or peer_uid(w.get_extra_info("socket"))!=10003:
                return
            async with asyncio.timeout(3):
                if json.loads(await r.readline(),object_pairs_hook=pairs)!={"key":b["key"],"day":b["day"].isoformat(),"revision":b["revision"]}:
                    return
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                rows=await conn.fetch("""SELECT restaurant_key,day,turnover,revision,complete FROM pilot.daily
                    WHERE restaurant_key=$1 AND day=$2 AND revision=$3""",b["key"],b["day"],b["revision"])
            if len(rows)!=1 or rows[0]["complete"] is not True or not fresh(b):
                return
            p=rows[0]
            w.write(json.dumps({"key":p["restaurant_key"],"day":p["day"].isoformat(),"revision":p["revision"],
                                "amount":str(p["turnover"]),"proof":PROOF},ensure_ascii=False).encode()+b"\n")
            await w.drain()
        except Exception:
            return
        finally:
            w.close()
            try: await w.wait_closed()
            except Exception: pass
    os.umask(0o117)
    need(not Path(SOCK).exists())
    server=await asyncio.start_unix_server(handle,SOCK,limit=1024)
    os.chmod(SOCK,0o660)
    print("PILOT_READER_READY",flush=True)
    try:
        async with server:
            await asyncio.wait_for(server.serve_forever(),max(0,(b["deadline"]-datetime.now(timezone.utc)).total_seconds()))
    except asyncio.TimeoutError:
        pass
    finally:
        await conn.close()


def serve():
    b=binding()
    os.environ.update(DATABASE_URL=f"postgresql://{AP}:{secret('auth')}@/{AUTH}?host={PG}",
        WOKKER_PORTAL_SESSION_SECRET=secret("session"),WOKKER_PORTAL_PILOT="1",WOKKER_PORTAL_PRIMARY="1")
    from routes import portal_session as central
    from deploy.central_entry_off import gate,archive
    import db
    attest_auth(b)
    async def read(key,day,revision):
        async with asyncio.timeout(5):
            r,w=await asyncio.open_unix_connection(SOCK,limit=1024)
            try:
                need(peer_uid(w.get_extra_info("socket"))==10002)
                w.write(json.dumps({"key":key,"day":day.isoformat(),"revision":revision},ensure_ascii=False).encode()+b"\n")
                await w.drain()
                row=json.loads(await r.readline(),object_pairs_hook=pairs)
                need(set(row)=={"key","day","revision","amount","proof"})
                return archive.ArchiveRow(row["key"],date.fromisoformat(row["day"]),row["revision"],Decimal(row["amount"]),row["proof"])
            finally:
                w.close()
                await w.wait_closed()
    @web.middleware
    async def private(request,handler):
        status=gate.boundary(request)
        if not status and not fresh(b): status=403
        return web.Response(status=status,headers=gate.HEADERS) if status else await handler(request)
    async def pools(app):
        await db.init_async_pool()
        try: yield
        finally:
            await db.close_async_pool();db.close_pool()
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/keys/tls.crt","/keys/tls.key")
    ctx.sni_callback=lambda sock,name,ctx: None if name==HOST else ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    app=web.Application(client_max_size=2048,middlewares=[private]);app.cleanup_ctx.append(pools)
    central.register_portal_session_routes(app)
    archive.mount_armed(app,archive.ArchiveApproval(b["principal"],b["key"],b["day"],b["revision"],b["amount"]),read,b["deadline"])
    need(not any(route.resource.canonical.startswith("/api/sales") for route in app.router.routes()))
    os.umask(0o177)
    web.run_app(app,path="/tmp/entry.sock",ssl_context=ctx,access_log=None,print=None)


class Local(HTTPSConnection):
    def connect(self):
        with socket.socket(socket.AF_UNIX) as raw:
            raw.settimeout(self.timeout);raw.connect("/tmp/entry.sock")
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)


def call(path,status,token=None,*,body=None,host=HOST,origin=ORIGIN,extra=()):
    conn=Local(HOST,context=ssl.create_default_context(cafile="/keys/tls.crt"),timeout=10)
    try:
        get=path==SESSION
        conn.putrequest("GET" if get else "POST",path,skip_host=True)
        conn.putheader("Host",host)
        if token: conn.putheader("Cookie",COOKIE+"="+token)
        if origin: conn.putheader("Origin",origin)
        for k,v in extra: conn.putheader(k,v)
        payload=None if get else json.dumps(body or {}).encode()
        if payload:
            conn.putheader("Content-Type","application/json");conn.putheader("Content-Length",str(len(payload)))
        conn.endheaders(payload);res=conn.getresponse();data=res.read(2049)
        need(res.status==status and len(data)<=2048)
        if path==ENTRY:
            need(res.headers["Cache-Control"]=="no-store" and not res.headers.get("Set-Cookie"))
            if status==200: return json.loads(data,object_pairs_hook=pairs)
            need(not data)
        if path in (LOGIN,LOGOUT) and status==200:
            jar=SimpleCookie()
            for h in res.headers.get_all("Set-Cookie"):jar.load(h)
            c=jar[COOKIE];need(c["secure"] and c["httponly"] and c["path"]=="/" and not c["domain"])
            if path==LOGIN:
                need(bool(c.value));return c.value
            need(not c.value)
    finally:
        conn.close()


def client(health=False):
    b=binding()
    call(SESSION,401)
    if health:return
    need(fresh(b))
    call(ENTRY,401);call(ENTRY,401,"x"*43)
    call(LOGIN,401,body={"login":"abc12","password":"unrelated-fixture"})
    call(LOGIN,404,body={"login":TEMP_LOGIN,"password":"invalid"},host="wrong.invalid")
    passwd=password(b)
    cookie=call(LOGIN,200,body={"login":TEMP_LOGIN,"password":passwd})
    del passwd
    try:
        call(SESSION,200,cookie)
        call(ENTRY,403,cookie,origin="https://bad.invalid")
        call(ENTRY,403,cookie,extra=[("Authorization","Bearer unrelated")])
        call(ENTRY,400,cookie,body={"restaurant_key":"foreign"})
        call("/api/sales/login",404,cookie)
        row=call(ENTRY,200,cookie)
        need(type(row) is dict and set(row)=={"historical_only","iiko_certified","proof","day","restaurant_key","turnover"}
             and row["historical_only"] is True and row["iiko_certified"] is False and row["proof"]==PROOF
             and row["day"]==b["day"].isoformat() and row["restaurant_key"]==b["key"]
             and Decimal(row["turnover"])==b["amount"] and fresh(b))
    finally:
        call(LOGOUT,200,cookie)
    call(SESSION,401,cookie);call(ENTRY,401,cookie)
    print("PILOT_OWNER_ARCHIVE_MATCH_REVOKED_OK",flush=True)


if __name__=="__main__":
    action=sys.argv[1] if len(sys.argv)==2 else ""
    uid={"seed":10004,"reader":10002,"portal":10003,"client":10003,"health":10003}.get(action)
    try:
        need(__debug__ and os.getenv("CLOSED_ARCHIVE_RUNTIME")=="1" and os.getuid()==uid
             and {n for _,n in socket.if_nameindex()}=={"lo"}
             and not any(os.getenv(k) for k in ("DATABASE_URL","WOKKER_PORTAL_SESSION_SECRET","BOT_TOKEN",
                 "IIKO_CLOUD_API_KEY","TELEGRAM_BOT_TOKEN","ADMIN_PASSWORD","WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN")))
        b=binding(reader=action=="reader")
        logging.disable(logging.CRITICAL)
        os.environ.update(ADMIN_PASSWORD="unused",RUN_MIGRATIONS="false")
        if action=="seed":seed()
        elif action=="reader":asyncio.run(reader_server())
        elif action=="portal":serve()
        elif action=="client":client()
        elif action=="health":client(health=True)
        else:raise ValueError("OFF")
    except (Exception,KeyboardInterrupt):
        if 'b' in globals() and b.get("kind")=="synthetic":
            raise
        print("PILOT_RUNTIME_HOLD",flush=True)
        raise SystemExit(78) from None
