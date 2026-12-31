"""Real native central routes, synthetic owner-only auth compartment and archive reader.

All secrets/accounts/values are generated fixtures. Never point at an existing DB.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import logging
import os
from pathlib import Path
import socket
import ssl
import struct
import sys
import time

import asyncpg
from aiohttp import web
import psycopg2

HOST = "wokkeruser.ru"
ORIGIN = "https://" + HOST
LOGIN = "/api/portal/login"
MOBILE = "/api/portal/mobile/login"
SESSION = "/api/portal/session"
LOGOUT = "/api/portal/logout"
ENTRY = "/api/portal/closed/sales-archive"
COOKIE = "__Host-wokker_portal"
PG = "/var/run/postgresql"
AUTH = "sales_archive_auth_lab"
PROJECTION = "sales_history_projection"
AP = "pilot_auth"
RP = "sales_history_reader"
DAY = date(2001, 1, 1)
REV = "a" * 64
AMOUNT = Decimal("100.10")
PROOF = "HISTORICAL_FILE_GROUP_MATCH_ONLY"
OWNER = 99
KEY = "own"
BASE = Path("/lab")
SOCK = "/reader/day.sock"
COUNT = Path("/reader/test-count")
UIDS = {"seed":10004, "reader":10002, "portal":10003, "check":10003, "peer":10005}
D = {"admin":"fixture_admin", "auth":AP, "reader":RP}


def unique_pairs(items):
    out={}
    for key,value in items:
        if key in out:
            raise ValueError("duplicate IPC field")
        out[key]=value
    return out


def secret(name):
    value = (Path("/keys") / name).read_text().strip()
    if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise SystemExit("fixture secret invalid")
    return value


def sync_connect(name, database):
    return psycopg2.connect(host=PG, dbname=database, user=D[name], password=secret(name),
                            connect_timeout=5)


def seed():
    from utils.security import hash_password
    password_hash = hash_password(secret("login"))
    c=sync_connect("admin", "postgres")
    try:
        c.autocommit = True
        with c.cursor() as q:
            q.execute("SELECT current_database(), current_user, current_setting('server_version_num')::int/10000, current_setting('listen_addresses')")
            assert q.fetchone() == ("postgres", "fixture_admin", 17, "")
            q.execute("CREATE ROLE auth_registry_owner NOLOGIN NOINHERIT")
            q.execute("CREATE ROLE sales_history_owner NOLOGIN NOINHERIT")
            q.execute("CREATE ROLE pilot_auth LOGIN NOINHERIT PASSWORD %s", (secret("auth"),))
            q.execute("CREATE ROLE sales_history_reader LOGIN NOINHERIT PASSWORD %s", (secret("reader"),))
            q.execute("ALTER ROLE sales_history_reader SET default_transaction_read_only TO on")
            q.execute("CREATE DATABASE sales_archive_auth_lab")
            q.execute("CREATE DATABASE sales_history_projection")
            q.execute("REVOKE ALL ON DATABASE postgres,template1,sales_archive_auth_lab,sales_history_projection FROM PUBLIC")
            q.execute("GRANT CONNECT ON DATABASE sales_archive_auth_lab TO pilot_auth")
            q.execute("GRANT CONNECT ON DATABASE sales_history_projection TO sales_history_reader")
            q.execute("ALTER ROLE pilot_auth IN DATABASE sales_archive_auth_lab SET search_path TO pilot,pg_catalog")
    finally:
        c.close()
    with sync_connect("admin", AUTH) as c:
        with c.cursor() as q:
            q.execute("""
            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            CREATE SCHEMA protected_registry AUTHORIZATION auth_registry_owner;
            CREATE SCHEMA pilot AUTHORIZATION auth_registry_owner;
            SET ROLE auth_registry_owner;
            CREATE TABLE protected_registry.accounts(
                user_id bigint PRIMARY KEY, login text UNIQUE NOT NULL, position text,
                is_super_admin bool, is_admin bool, is_fired bool, permissions jsonb,
                password_hash text, unrelated_private_fixture text);
            CREATE TABLE protected_registry.directory(key text PRIMARY KEY, name text, force_status text);
            CREATE VIEW pilot.users WITH (security_barrier=true) AS
                SELECT user_id,login,position,is_super_admin,is_admin,is_fired,permissions,password_hash,
                       false AS lock_sentinel
                FROM protected_registry.accounts WHERE user_id=99;
            CREATE VIEW pilot.restaurants WITH (security_barrier=true) AS
                SELECT key,name,force_status FROM protected_registry.directory WHERE key='own';
            CREATE TABLE pilot.web_sessions(token text PRIMARY KEY, user_id bigint NOT NULL CHECK(user_id=99),
                                          last_used_at timestamptz NOT NULL);
            GRANT USAGE ON SCHEMA pilot TO pilot_auth;
            GRANT SELECT ON pilot.users,pilot.restaurants,pilot.web_sessions TO pilot_auth;
            -- PostgreSQL row lock needs UPDATE permission; only a non-writable
            -- computed column gets it. No mutable user field is granted.
            GRANT UPDATE(lock_sentinel) ON pilot.users TO pilot_auth;
            GRANT INSERT(token,user_id,last_used_at),UPDATE(last_used_at),DELETE ON pilot.web_sessions TO pilot_auth;
            """)
            for uid,login,pos,owner,fired in [(99,"lab99","Owner",True,False),
                    (95,"lab95","Other owner",True,False),(98,"lab98","Территориальный управляющий",False,False),
                    (97,"lab97","тайный гость",False,False),(96,"lab96","Owner",True,True)]:
                q.execute("INSERT INTO protected_registry.accounts VALUES(%s,%s,%s,%s,true,%s,'{}',%s,'unused-fixture')",
                          (uid,login,pos,owner,fired,password_hash))
            q.execute("INSERT INTO protected_registry.directory VALUES ('own','Own','open'),('foreign','Other','open'),('closed','Closed','closed')")
            q.execute("SELECT count(*) FROM pilot.web_sessions")
            assert q.fetchone() == (0,)
            q.execute("RESET ROLE")
    with sync_connect("admin", PROJECTION) as c:
        with c.cursor() as q:
            q.execute("""
            REVOKE ALL ON SCHEMA public FROM PUBLIC;
            CREATE SCHEMA pilot AUTHORIZATION sales_history_owner;
            SET ROLE sales_history_owner;
            CREATE TABLE pilot.snap(restaurant_key text,day date,turnover numeric,revision text,complete bool);
            CREATE VIEW pilot.daily WITH (security_barrier=true) AS
                SELECT restaurant_key,day,turnover,revision,complete FROM pilot.snap
                WHERE restaurant_key='own' AND day='2001-01-01' AND SESSION_USER='sales_history_reader';
            GRANT USAGE ON SCHEMA pilot TO sales_history_reader;
            GRANT SELECT ON pilot.daily TO sales_history_reader;
            RESET ROLE;
            """)
            q.execute("INSERT INTO pilot.snap VALUES ('own','2001-01-01',100.10,%s,true),('foreign','2001-01-01',900,%s,true)",(REV,REV))
    print("SYNTHETIC_ISOLATED_AUTH_AND_PROJECTION_OK",flush=True)


def deny_sync(c, sql, allowed=("42501",)):
    try:
        with c:
            with c.cursor() as q:
                q.execute(sql)
    except psycopg2.Error as e:
        assert e.pgcode in allowed, e.pgcode
    else:
        raise AssertionError("unexpected grant")


def deny_cross(name, database):
    try:
        c = sync_connect(name,database)
    except psycopg2.Error as e:
        # libpq supplies no SQLSTATE for connection startup errors; same
        # exact local socket + same role/password succeeds in permitted DB.
        assert "permission denied for database" in str(e)
    else:
        c.close()
        raise AssertionError("cross database connected")


def auth_attest():
    deny_cross("auth", PROJECTION)
    deny_cross("auth", "postgres")
    c=sync_connect("auth", AUTH)
    try:
        with c, c.cursor() as q:
            q.execute("""
            SELECT current_user, current_database(), inet_server_addr() IS NULL,
                count(*), count(*) FILTER(WHERE user_id=99)
            FROM pilot.users GROUP BY 1,2,3
            """)
            assert q.fetchone() == (AP,AUTH,True,1,1)
            q.execute("SELECT count(*) FROM pilot.restaurants WHERE key<>'own'")
            assert q.fetchone() == (0,)
            q.execute("""
            SELECT NOT EXISTS(SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=current_user)
                AND NOT has_database_privilege(current_database(),'CREATE,TEMP')
                AND NOT has_schema_privilege('protected_registry','USAGE')
                AND NOT has_schema_privilege('pilot','CREATE')
                AND NOT has_table_privilege('pilot.users','INSERT,DELETE,TRUNCATE')
                AND NOT has_column_privilege('pilot.users','password_hash','UPDATE')
                AND NOT has_column_privilege('pilot.users','is_super_admin','UPDATE')
                AND has_column_privilege('pilot.users','lock_sentinel','UPDATE')
                AND NOT has_column_privilege('pilot.web_sessions','user_id','UPDATE')
            """)
            assert q.fetchone() == (True,)
            q.execute("SELECT user_id FROM users WHERE user_id=99 FOR UPDATE")
            assert q.fetchone() == (99,)
        for sql in ("SELECT * FROM protected_registry.accounts",
                    "UPDATE users SET is_super_admin=false",
                    "UPDATE users SET password_hash='forged'",
                    "UPDATE users SET permissions='{}'",
                    "UPDATE restaurants SET force_status='open'",
                    "UPDATE web_sessions SET user_id=95",
                    "CREATE TABLE pilot.forbidden(id int)",
                    "CREATE TEMP TABLE forbidden(id int)"):
            deny_sync(c,sql)
        deny_sync(c,"UPDATE users SET lock_sentinel=true",("0A000","55000","42501"))
        deny_sync(c,"INSERT INTO web_sessions VALUES('dummy',95,NOW())",("23514",))
    finally:
        c.close()
    print("AUTH_VIEW_ROW_LOCK_AND_LEAST_PRIVILEGE_OK",flush=True)


async def reader_server():
    # The reader imports neither portal routes nor their database config.
    def peer_uid(sock):
        return struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]
    conn = await asyncpg.connect(host=PG,user=RP,password=secret("reader"),database=PROJECTION,
                                 timeout=5,command_timeout=5)
    deny_cross("reader", AUTH)
    deny_cross("reader", "postgres")
    c=sync_connect("reader", PROJECTION)
    try:
        for query in ("SELECT * FROM pilot.snap", "UPDATE pilot.snap SET turnover=0"):
            # Tests must distinguish ACL denial from default read-only.
            with c:
                with c.cursor() as q:
                    q.execute("SET LOCAL transaction_read_only=off")
                    try:
                        q.execute(query)
                    except psycopg2.Error as e:
                        assert e.pgcode == "42501"
                    else:
                        raise AssertionError("base table privilege")
    finally:
        c.close()
    sql=(BASE/"deploy/sales_history_pilot_off/attest.sql").read_text()
    query=sql[sql.index("WITH identity AS"):sql.index("ROLLBACK;")]
    async with conn.transaction(isolation="repeatable_read",readonly=True):
        assert await conn.fetchval(query) is True
        assert await conn.fetchval("SELECT count(*) FROM pilot.daily WHERE restaurant_key='foreign'")==0
    count=0
    async def handle(r,w):
        nonlocal count
        try:
            if peer_uid(w.get_extra_info("socket")) != 10003:
                return
            async with asyncio.timeout(3):
                if json.loads(await r.readline(),object_pairs_hook=unique_pairs) != {"key":KEY,"day":DAY.isoformat(),"revision":REV}:
                    return
            count+=1
            temporary=COUNT.with_suffix(".tmp")
            temporary.write_text(str(count));temporary.chmod(0o640)
            temporary.replace(COUNT)
            # Controlled fixture delay makes revoke-in-flight observable.
            await asyncio.sleep(1.2)
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                rows=await conn.fetch("""SELECT restaurant_key,day,turnover,revision,complete
                   FROM pilot.daily WHERE restaurant_key=$1 AND day=$2 AND revision=$3""",KEY,DAY,REV)
            if len(rows)!=1 or rows[0]["complete"] is not True:
                return
            row=rows[0]
            data={"key":row["restaurant_key"],"day":row["day"].isoformat(),"revision":row["revision"],
                  "amount":str(row["turnover"]),"proof":PROOF}
            w.write(json.dumps(data).encode()+b"\n")
            await w.drain()
        except (ValueError,UnicodeError,asyncio.TimeoutError,asyncpg.PostgresError):
            return
        finally:
            w.close()
            await w.wait_closed()
    os.umask(0o117)
    # Restart only this previously created isolated container. Its volume
    # contains no source data; clear only our own fixture socket/counter.
    for p in (Path(SOCK),COUNT,COUNT.with_suffix(".tmp")):
        if p.exists():
            p.unlink()
    server=await asyncio.start_unix_server(handle,SOCK,limit=512)
    os.chmod(SOCK,0o660)
    print("ARCHIVE_READER_READY",flush=True)
    async with server:
        await server.serve_forever()


def serve():
    os.environ.update(DATABASE_URL=f"postgresql://{AP}:{secret('auth')}@/{AUTH}?host={PG}",
                      WOKKER_PORTAL_SESSION_SECRET=secret("session"),WOKKER_PORTAL_PILOT="1",
                      WOKKER_PORTAL_PRIMARY="1")
    from deploy.central_entry_off import gate, archive
    from routes import portal_session as central
    import db
    auth_attest()

    async def read(key,day,revision):
        async with asyncio.timeout(5):
            r,w=await asyncio.open_unix_connection(SOCK,limit=512)
            try:
                if gate.peer(w.get_extra_info("socket"))!=10002:
                    raise ValueError("untrusted peer")
                w.write(json.dumps({"key":key,"day":day.isoformat(),"revision":revision}).encode()+b"\n")
                await w.drain()
                row=json.loads(await r.readline(),object_pairs_hook=unique_pairs)
                if set(row)!={"key","day","revision","amount","proof"}:
                    raise ValueError("invalid row")
                return archive.ArchiveRow(row["key"],date.fromisoformat(row["day"]),row["revision"],
                                          Decimal(row["amount"]),row["proof"])
            finally:
                w.close()
                await w.wait_closed()

    @web.middleware
    async def private(request,handler):
        status=gate.boundary(request)
        return web.Response(status=status, headers=gate.HEADERS) if status else await handler(request)

    async def pools(app):
        await db.init_async_pool()
        try:
            yield
        finally:
            await db.close_async_pool()
            db.close_pool()

    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain("/keys/tls.crt","/keys/tls.key")
    ctx.sni_callback=lambda sock,name,ctx: None if name==HOST else ssl.ALERT_DESCRIPTION_UNRECOGNIZED_NAME
    app=web.Application(client_max_size=2048,middlewares=[private])
    app.cleanup_ctx.append(pools)
    central.register_portal_session_routes(app)
    assert not any(route.resource.canonical==ENTRY for route in app.router.routes())
    archive.mount_fixture(app) # OFF by default
    assert not any(route.resource.canonical==ENTRY for route in app.router.routes())
    archive.mount_fixture(app,archive.ArchiveApproval(OWNER,KEY,DAY,REV,AMOUNT),read)
    assert not any(route.resource.canonical.startswith("/api/sales") for route in app.router.routes())
    os.umask(0o177)
    web.run_app(app,path="/tmp/entry.sock",ssl_context=ctx,access_log=None,print=None)


class Local(HTTPSConnection):
    def connect(self):
        with socket.socket(socket.AF_UNIX) as raw:
            raw.settimeout(self.timeout)
            raw.connect("/tmp/entry.sock")
            self.sock=self._context.wrap_socket(raw,server_hostname=self.host)


def call(path,status,token=None,*,body=None,host=HOST,origin=ORIGIN,extra=()):
    conn=Local(HOST,context=ssl.create_default_context(cafile="/keys/tls.crt"),timeout=10)
    try:
        read=path==SESSION
        conn.putrequest("GET" if read else "POST",path,skip_host=True)
        conn.putheader("Host",host)
        if token:
            conn.putheader("Cookie",COOKIE+"="+token)
        if origin:
            conn.putheader("Origin",origin)
        for k,v in extra:
            conn.putheader(k,v)
        payload=None if read else json.dumps(body or {}).encode()
        if payload:
            conn.putheader("Content-Type","application/json")
            conn.putheader("Content-Length",str(len(payload)))
        conn.endheaders(payload)
        response=conn.getresponse()
        data=response.read()
        assert response.status==status,(path,response.status,status)
        if path==ENTRY:
            assert response.headers["Cache-Control"]=="no-store" and not response.headers.get("Set-Cookie")
            if status==200:
                assert json.loads(data)=={"historical_only":True,"iiko_certified":False,"proof":PROOF,
                                         "restaurant_key":KEY,"day":DAY.isoformat(),"turnover":str(AMOUNT)}
            else:
                assert data==b""
        if path in (LOGIN,MOBILE,LOGOUT) and status==200:
            jar=SimpleCookie()
            for header in response.headers.get_all("Set-Cookie"):
                jar.load(header)
            cookie=jar[COOKIE]
            assert cookie["secure"] and cookie["httponly"] and cookie["path"]=="/" and not cookie["domain"]
            if path==LOGOUT:
                assert not cookie.value
            else:
                assert cookie.value and cookie.value.startswith("m.")==(path==MOBILE)
                return cookie.value
    finally:
        conn.close()


def assert_reader_denies(payload):
    with socket.socket(socket.AF_UNIX) as raw:
        raw.settimeout(4)
        raw.connect(SOCK)
        raw.sendall(payload+b"\n")
        try:
            assert raw.recv(512)==b""
        except ConnectionResetError:
            pass


def check(mode):
    # The fixture password enters via stdin, not command line or logs.
    creds={"login":"lab99","password":sys.stdin.readline().strip()}
    if mode=="health":
        call(SESSION,401)
        return
    if mode=="negatives":
        for name in ("lab95","lab98","lab97","lab96"):
            call(LOGIN,401,body=creds|{"login":name})
        call(LOGIN,404,body=creds,host="bad.invalid")
        call(LOGIN,403,body=creds,origin="https://bad.invalid")
        call(ENTRY,401)
        call(ENTRY,401,"x"*43)
        old=call(LOGIN,200,body=creds)
        call(LOGIN,401,body=creds|{"password":"unrelated-"+creds["password"]})
        owner=call(LOGIN,200,old,body=creds)
        assert old!=owner
        call(ENTRY,401,old)
        call(ENTRY,404,owner,host="bad.invalid")
        call(ENTRY,403,owner,origin=None)
        for header in ("Authorization","X-Forwarded-Host","X-User-Id","X-Token"):
            call(ENTRY,403,owner,extra=[(header,"fixture")])
        call(ENTRY,401,owner,extra=[("Cookie",COOKIE+"="+owner)])
        call(ENTRY,400,owner,body={"restaurant_key":"foreign"})
        for path in ("/api/sales/login","/api/portal/sales/overview","/day"):
            call(path,404,owner)
        call(ENTRY,200,owner)
        mobile=call(MOBILE,200,body=creds)
        call(ENTRY,200,mobile)
        for payload in ({"key":"foreign","day":DAY.isoformat(),"revision":REV},
                        {"key":KEY,"day":"2001-01-02","revision":REV},
                        {"key":KEY,"day":DAY.isoformat(),"revision":"b"*64},
                        {"key":KEY,"day":DAY.isoformat(),"revision":REV,"cookie":"fixture"}):
            assert_reader_denies(json.dumps(payload).encode())
        assert_reader_denies(b'{"key":"foreign","key":"own","day":"2001-01-01","revision":"'+REV.encode()+b'"}')
        call(LOGOUT,200,mobile)
        call(ENTRY,401,mobile)
        before=int(COUNT.read_text())
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(call,ENTRY,401,owner)
            deadline=time.monotonic()+4
            while int(COUNT.read_text())==before and time.monotonic()<deadline:
                time.sleep(.025)
            assert int(COUNT.read_text())==before+1
            call(LOGOUT,200,owner)
            future.result(timeout=8)
        call(SESSION,401,owner)
        call(ENTRY,401,owner)
        expired=call(LOGIN,200,body=creds)
        with sync_connect("auth",AUTH) as c:
            with c.cursor() as q:
                q.execute("UPDATE web_sessions SET last_used_at=NOW()-interval '31 days'")
                assert q.rowcount==1
        call(ENTRY,401,expired)
        call(LOGOUT,200,expired)
        print("NATIVE_LOGIN_ARCHIVE_ONLY_AND_REVOKE_IN_FLIGHT_OK",flush=True)
        return
    if mode in ("up","down","mismatch","demoted","closed"):
        owner=call(LOGIN,200,body=creds)
        call(SESSION,200,owner)
        call(ENTRY,{"up":200,"down":503,"mismatch":503,"demoted":403,"closed":403}[mode],owner)
        call(LOGOUT,200,owner)
        print(mode.upper()+"_OK",flush=True)
        return
    raise AssertionError("fixture action")


async def peer():
    r,w=await asyncio.open_unix_connection(SOCK)
    try:
        w.write(json.dumps({"key":KEY,"day":DAY.isoformat(),"revision":REV}).encode()+b"\n")
        await w.drain()
        try:
            assert not await r.read()
        except ConnectionResetError:
            pass
    finally:
        w.close()
        try:
            await w.wait_closed()
        except ConnectionResetError:
            pass
    print("FOREIGN_UID_DENIED")


if __name__=="__main__":
    action=sys.argv[1]
    forbidden=("DATABASE_URL","WOKKER_PORTAL_SESSION_SECRET","BOT_TOKEN","IIKO_CLOUD_API_KEY",
               "TELEGRAM_BOT_TOKEN","ADMIN_PASSWORD","WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN")
    if (not __debug__ or os.getenv("CENTRAL_ARCHIVE_FIXTURE")!="1" or os.getuid()!=UIDS.get(action)
            or any(os.getenv(k) for k in forbidden)
            or set(socket.if_nameindex())!={(1,"lo")}):
        raise SystemExit("OFF")
    logging.disable(logging.CRITICAL)
    os.environ.update(ADMIN_PASSWORD="unused",RUN_MIGRATIONS="false")
    if action=="seed":
        os.environ["DATABASE_URL"]="unused"
        seed()
    elif action=="reader":
        asyncio.run(reader_server())
    elif action=="portal":
        serve()
    elif action=="check":
        check(sys.argv[2])
    elif action=="peer":
        asyncio.run(peer())
