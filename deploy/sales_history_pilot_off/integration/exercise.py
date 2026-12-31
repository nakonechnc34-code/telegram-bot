"""Synthetic only; isolated DBs and OS peers. No real DSN, credentials or workers."""
import asyncio
from datetime import date
from decimal import Decimal
import hashlib
import hmac
import os
from pathlib import Path
import socket
import struct
import sys
import ssl
import subprocess

import asyncpg
from aiohttp import web, ClientSession, UnixConnector, ClientTimeout
from aiohttp.test_utils import TestClient, TestServer

from deploy.sales_history_pilot_off.export_review import Proof, Projection, export_fixture

DAY = date(2001,1,1)
REV = "a"*64
PG = "/var/run/postgresql"
SOCK = "/reader/day.sock"
KEYDIR = Path("/keys")
ROOT = Path(__file__).resolve().parents[1]
ROLES = {"sales_history_reader":"reader", "sales_history_export_reader":"export",
         "pilot_auth":"auth", "fixture_admin":"admin"}


def secret(name):
    value=(KEYDIR/name).read_text()
    if len(value)!=64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("fixture secret invalid")
    return value


async def connect(role, db):
    return await asyncpg.connect(host=PG,user=role,password=secret(ROLES[role]),database=db,
                                 timeout=5,command_timeout=5)


def db_key(cookie):
    return hmac.new(bytes.fromhex(secret("session")),b"wokker-web-portal-v1\x00"+cookie.encode(),hashlib.sha256).hexdigest()


async def seed():
    source = await connect("sales_history_export_reader","sales_history_export_fixture")
    try:
        projection = await export_fixture(source,Proof("own",DAY,REV,Decimal("100.10"),2,False))
    finally:
        await source.close()
    # Only disposable seed role holds write access; app processes cannot do this.
    conn = await connect("fixture_admin","sales_history_projection")
    try:
        await conn.execute("INSERT INTO pilot.snap VALUES($1,$2,$3,$4,$5)",
            projection.restaurant_key,projection.day,projection.turnover,projection.revision,projection.complete)
        await conn.execute("INSERT INTO pilot.snap VALUES('foreign','2001-01-01',700,$1,true)",REV)
    finally:
        await conn.close()
    conn = await connect("fixture_admin","sales_history_auth_fixture")
    try:
        for cookie,uid in [("x"*43,99),("m."+"y"*43,99),("z"*43,98),("g"*43,97),("f"*43,96),("e"*43,99)]:
            await conn.execute("""INSERT INTO web_sessions VALUES($1,$2,
                 CASE WHEN $3 THEN now()-interval '31 days' ELSE now()-interval '1 day' END)""",
                 db_key(cookie),uid,cookie.startswith("e"))
    finally:
        await conn.close()
    print("SYNTHETIC_EXPORT_TO_PROJECTION_OK",flush=True)


async def denied_cross_db(role, database):
    try:
        connection = await connect(role,database)
    except asyncpg.PostgresError as exc:
        assert exc.sqlstate == "42501"
    else:
        await connection.close()
        raise AssertionError("cross database connected")


async def reader_server():
    await denied_cross_db("sales_history_reader","fixture_admin")
    await denied_cross_db("sales_history_reader","sales_history_auth_fixture")
    await denied_cross_db("sales_history_reader","sales_history_export_fixture")
    conn = await connect("sales_history_reader","sales_history_projection")
    # Execute exact catalog assertion from #952 (no business table reads).
    sql=(ROOT/"attest.sql").read_text()
    query=sql[sql.index("WITH identity AS"):sql.index("ROLLBACK;")]
    async with conn.transaction(isolation="repeatable_read",readonly=True):
        assert await conn.fetchval(query) is True
    assert await conn.fetchval("SELECT count(*) FROM pilot.daily WHERE restaurant_key='foreign'")==0
    for sql in ("SELECT * FROM pilot.snap","UPDATE pilot.snap SET turnover=0"):
        try:
            async with conn.transaction():
                await conn.execute("SET LOCAL transaction_read_only=off")
                await conn.execute(sql)
        except asyncpg.PostgresError as exc:
            assert exc.sqlstate=="42501"
        else:
            raise AssertionError("unexpected base privilege")
    calls=0
    app=web.Application(client_max_size=512)
    async def day(request):
        nonlocal calls
        sock=request.transport.get_extra_info("socket")
        _,uid,_=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        if uid!=10003 or any(name in request.headers for name in ("Cookie","Authorization","X-Token","Scope")):
            raise web.HTTPForbidden()
        body=await request.json()
        if body!={"key":"own","day":DAY.isoformat(),"revision":REV}:
            raise web.HTTPForbidden()
        calls+=1
        async with conn.transaction(isolation="repeatable_read",readonly=True):
            rows=await conn.fetch("""SELECT restaurant_key,day,turnover,revision,complete FROM pilot.daily
                WHERE restaurant_key=$1 AND day=$2 AND revision=$3""","own",DAY,REV)
        if len(rows)!=1 or rows[0]["complete"] is not True:
            raise web.HTTPServiceUnavailable()
        p=dict(rows[0]);p["turnover"]=str(p["turnover"]);p["day"]=p["day"].isoformat()
        print("PRIVATE_READER_CALL",calls,flush=True)
        return web.json_response(p)
    app.router.add_post("/day",day)
    runner=web.AppRunner(app,access_log=None)
    await runner.setup()
    os.umask(0o117)
    await web.UnixSite(runner,SOCK).start()
    os.chmod(SOCK,0o660)
    print("PRIVATE_READER_READY",flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await conn.close()


async def portal_test():
    from routes import portal_session
    from deploy.sales_history_pilot_off.auth_review import Approval, make_fixture_handler
    import db
    await denied_cross_db("pilot_auth","fixture_admin")
    await denied_cross_db("pilot_auth","sales_history_projection")
    await denied_cross_db("pilot_auth","sales_history_export_fixture")
    await db.init_async_pool()
    async def reader(k,d,r):
        async with ClientSession(connector=UnixConnector(path=SOCK),timeout=ClientTimeout(total=3)) as c:
            async with c.post("http://localhost/day",json={"key":k,"day":d.isoformat(),"revision":r}) as res:
                res.raise_for_status()
                row=await res.json()
        return Projection(row["restaurant_key"],date.fromisoformat(row["day"]),row["revision"],
                          Decimal(row["turnover"]),row["complete"])
    app=web.Application(client_max_size=1024)
    app.router.add_post("/fixture",make_fixture_handler(Approval(99,"own",DAY,REV),reader))
    app.router.add_post("/api/portal/logout",portal_session.handle_portal_logout)
    body=dict(channel="all",period="custom",restaurant_key="own",date_from=DAY.isoformat(),date_to=DAY.isoformat())
    def headers(cookie="x"*43):
        return {"Host":portal_session.PORTAL_HOST,"Origin":portal_session.PORTAL_ORIGIN,
                "Cookie":f"{portal_session.PORTAL_COOKIE_NAME}={cookie}"}
    try:
        async with TestClient(TestServer(app)) as c:
            async def post(status,h=None,b=body):
                resp=await c.post("/fixture",headers=headers() if h is None else h,json=b)
                assert resp.status==status,(resp.status,status)
                assert resp.headers["Cache-Control"]=="no-store"
                return await resp.json()
            assert (await post(200))["turnover"]=="100.10"
            assert (await post(200,headers("m."+"y"*43)))["turnover"]=="100.10"
            # Verify real helper UPDATE of last_used_at in its dedicated DB.
            async with db.get_pool().acquire() as conn:
                assert await conn.fetchval("SELECT last_used_at > now()-interval '1 minute' FROM web_sessions WHERE token=$1",db_key("x"*43))
            await post(403,headers("z"*43))
            for cookie in ["g"*43,"f"*43,"e"*43,"q"*43]:
                await post(401,headers(cookie))
            await post(401,headers()|{"Authorization":"Bearer fixture"})
            await post(401,headers()|{"Origin":"https://other.invalid"})
            await post(403,b=body|{"restaurant_key":"foreign"})
            await post(403,b=body|{"date_to":"2001-01-02"})
            assert (await c.post("/api/portal/logout",headers=headers(),json={})).status==200
            await post(401)
            async with db.get_pool().acquire() as conn:
                assert not await conn.fetchval("SELECT EXISTS(SELECT FROM web_sessions WHERE token=$1)",db_key("x"*43))
            # Direct private API rejects out-of-bound payload and forwarded identity.
            async with ClientSession(connector=UnixConnector(path=SOCK)) as private:
                for payload,extra in [({"key":"foreign","day":DAY.isoformat(),"revision":REV},{}),
                    ({"key":"own","day":DAY.isoformat(),"revision":REV},{"Cookie":"fixture"})]:
                    async with private.post("http://localhost/day",json=payload,headers=extra) as resp:
                        assert resp.status==403
            print("REAL_SESSION_TTL_LOGOUT_ROLE_IPC_OK",flush=True)
    finally:
        await db.close_async_pool()
        db.close_pool()


async def reject_peer():
    # Run inside an unrelated UID sharing IPC group; SO_PEERCRED denies it.
    async with ClientSession(connector=UnixConnector(path=SOCK)) as c:
        async with c.post("http://localhost/day",json={"key":"own","day":DAY.isoformat(),"revision":REV}) as res:
            assert res.status==403
    print("UNTRUSTED_IPC_PEER_DENIED",flush=True)


if __name__=="__main__":
    action=sys.argv[1]
    if os.getenv("WOKKER_HISTORY_FIXTURE")!="1" or os.getuid()!={"seed":10004,"reader":10002,"portal":10003,"peer":10005}[action]:
        raise SystemExit("OFF")
    if any(os.getenv(k) for k in ("DATABASE_URL","WOKKER_PORTAL_SESSION_SECRET","IIKO_CLOUD_API_KEY","BOT_TOKEN")):
        raise SystemExit("fixture refused")
    if action=="portal":
        os.environ.update(DATABASE_URL="postgresql://pilot_auth:"+secret("auth")+"@/sales_history_auth_fixture?host="+PG,
            ADMIN_PASSWORD="fixture-only",WOKKER_PORTAL_SESSION_SECRET=secret("session"))
    asyncio.run({"seed":seed,"reader":reader_server,"portal":portal_test,"peer":reject_peer}[action]())
