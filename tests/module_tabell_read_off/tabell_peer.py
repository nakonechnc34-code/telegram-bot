"""Synthetic private Tabell read-only peer; no session DB or write handler."""
import asyncio
from contextlib import contextmanager
import hmac
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import struct
import sys
import psycopg2

from contract import make_proof, peer_proof

PATH="/tabell/read.sock"
DIRECTORY="/api/portal/timesheet/restaurants"
WORKSPACE="/api/timesheet/workspace"
EXACT={DIRECTORY,WORKSPACE}
FIELDS=("user_id","position","is_admin","is_super_admin","permissions","is_fired","restaurant_key")
LIMIT=64*1024

def secret(name):
    assert name in ("tabell","tabell-peer")
    s=(Path("/keys")/name).read_text().strip()
    assert len(s)==64 and all(c in "0123456789abcdef" for c in s)
    return s

def peer(writer):
    sock=writer.get_extra_info("socket")
    return struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]

def actor(user):return {key:user.get(key) for key in FIELDS}

def wire(value):return json.dumps(value,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()

async def forward(request,user):
    from routes.portal_session import get_portal_session_user
    if request.path not in EXACT:return 404,None
    try:
        async with asyncio.timeout(6):
            reader,writer=await asyncio.open_unix_connection(PATH,limit=LIMIT)
            try:
                if peer(writer)!=10006:return 503,None
                nonce=(await reader.readexactly(32)).decode("ascii")
                payload=wire(actor(user));key=bytes.fromhex(secret("tabell-peer"))
                proof=make_proof(key,nonce,request.path,"",payload)
                writer.write(wire([request.path,proof])+b"\n"+payload+b"\n")
                await writer.drain()
                status,data=json.loads(await reader.readline())
            finally:
                writer.close();await writer.wait_closed()
        latest=await get_portal_session_user(request)
        if latest is None:return 401,None
        if actor(latest)!=actor(user):return 403,None
        return (200,data) if status==200 else (503,None)
    except (OSError,EOFError,ValueError,TypeError,TimeoutError):
        return 503,None

@contextmanager
def restricted():
    conn=psycopg2.connect(host="/var/run/postgresql",dbname="tabell_reader_ci",
                          user="tabell_ci_reader",password=secret("tabell"),connect_timeout=4)
    try:
        conn.set_session(readonly=True)
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_user,session_user,current_database()")
                assert cur.fetchone()==("tabell_ci_reader","tabell_ci_reader","tabell_reader_ci")
                cur.execute("SHOW transaction_read_only")
                assert cur.fetchone()==("on",)
            yield conn
    finally:conn.close()

async def serve():
    assert sys.argv[1:]==["--synthetic"] and os.getuid()==10006 and os.getenv("ENTRY_FIXTURE")=="1"
    assert not any(os.getenv(k) for k in ("DATABASE_URL","WOKKER_PORTAL_SESSION_SECRET","BOT_TOKEN","IIKO_CLOUD_API_KEY"))
    os.environ.update(DATABASE_URL="unused",ADMIN_PASSWORD="unused")
    from routes import timesheet
    timesheet.get_conn=restricted
    assert "app" not in sys.modules
    # Concrete #941 matrix blocker; not registered, do not broaden ACL to satisfy.
    try:
        timesheet._sync_timesheet_matrix(2,"2001-01-01","2001-01-31",True,portal_restaurant="tabell-a")
    except (psycopg2.errors.UndefinedTable,psycopg2.errors.InsufficientPrivilege):pass
    else:raise AssertionError("matrix unexpectedly permitted")
    async def dispatch(reader,writer):
        if peer(writer)!=10003:return 403,None
        nonce=secrets.token_hex(16);writer.write(nonce.encode());await writer.drain()
        path,proof=json.loads(await reader.readline());payload=(await reader.readline()).removesuffix(b"\n")
        if path not in EXACT:return 404,None
        if not hmac.compare_digest(proof,peer_proof(bytes.fromhex(secret("tabell-peer")),nonce,path,"",payload)):
            return 403,None
        user=json.loads(payload)
        if type(user) is not dict or set(user)!=set(FIELDS) or type(user["user_id"]) is not int or user["user_id"]<=0:
            return 403,None
        if not timesheet.portal_timesheet_allowed(user):return 403,None
        value=await asyncio.to_thread(timesheet._sync_timesheet_restaurants if path==DIRECTORY
                                      else timesheet._sync_workspace_settings,user)
        while Path("/tmp/pause").exists():
            Path("/tmp/waiting").touch();await asyncio.sleep(.025)
        return 200,value
    async def handle(reader,writer):
        try:
            async with asyncio.timeout(5):
                try:result=await dispatch(reader,writer)
                except (ValueError,TypeError,RecursionError):result=(400,None)
                except psycopg2.Error:result=(503,None)
                writer.write(wire(result)+b"\n");await writer.drain()
        except (OSError,EOFError,TimeoutError):pass
        finally:writer.close()
    stop=asyncio.Event();asyncio.get_running_loop().add_signal_handler(signal.SIGTERM,stop.set)
    path=Path(PATH);path.unlink(missing_ok=True)
    async with await asyncio.start_unix_server(handle,PATH,limit=LIMIT):
        path.chmod(0o660);await stop.wait()

if __name__=="__main__":
    assert __debug__
    asyncio.run(serve())
