"""Synthetic private Orders read-side, actual operation() in restricted PG17."""
import asyncio
import hmac
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import struct
import sys
import asyncpg
from contract import make_proof,peer_proof

PATH="/orders/read.sock"
PREFIX="/api/portal/orders/"
ACTIONS={"setup","history","form","territory_queue","summary"}
FIELDS=("user_id","position","is_admin","is_super_admin","permissions","is_fired","restaurant_key")
LIMIT=256*1024

def secret(name):
    assert name in ("orders","orders-peer")
    s=(Path("/keys")/name).read_text().strip()
    assert len(s)==64 and all(c in "0123456789abcdef" for c in s)
    return s

def peer(writer):
    sock=writer.get_extra_info("socket")
    return struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]

def wire(value):return json.dumps(value,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()

async def forward(request,actor,action,body):
    from routes.portal_session import get_portal_session_user
    if action not in ACTIONS or request.path!=PREFIX+action:return 404,{"error":"Недоступно."}
    try:
        async with asyncio.timeout(6):
            reader,writer=await asyncio.open_unix_connection(PATH,limit=LIMIT)
            try:
                if peer(writer)!=10007:return 503,{"error":"Заказы недоступны."}
                nonce=(await reader.readexactly(32)).decode("ascii")
                payload=wire([actor["user_id"],body]);key=bytes.fromhex(secret("orders-peer"))
                proof=make_proof(key,nonce,request.path,"",payload)
                writer.write(wire([request.path,proof])+b"\n"+payload+b"\n");await writer.drain()
                status,data=json.loads(await reader.readline())
            finally:writer.close();await writer.wait_closed()
        current=await get_portal_session_user(request)
        if current is None:return 401,{"error":"Войди через рабочий портал."}
        if any(current.get(k)!=actor.get(k) for k in FIELDS):return 403,{"error":"Доступ запрещён."}
        if status in (200,400,403,404,409) and type(data) is dict:return status,data
    except (OSError,EOFError,ValueError,TypeError,TimeoutError):pass
    return 503,{"error":"Заказы недоступны."}

async def serve():
    assert sys.argv[1:]==["--synthetic"] and os.getuid()==10007 and os.getenv("ENTRY_FIXTURE")=="1"
    assert not any(os.getenv(k) for k in ("DATABASE_URL","WOKKER_PORTAL_SESSION_SECRET","BOT_TOKEN","IIKO_CLOUD_API_KEY"))
    os.environ.update(DATABASE_URL="unused",ADMIN_PASSWORD="unused")
    from routes import procurement
    assert "app" not in sys.modules
    async with asyncpg.create_pool(host="/var/run/postgresql",database="orders_reader_ci",user="orders_ci_reader",
               password=secret("orders"),min_size=1,max_size=2,command_timeout=4) as pool:
        async with pool.acquire() as conn:
            assert tuple(await conn.fetchrow("SELECT current_user,session_user,current_database()"))==(
                "orders_ci_reader","orders_ci_reader","orders_reader_ci")
            assert await conn.fetchval("SHOW default_transaction_read_only")=="on"
        async def dispatch(reader,writer):
            if peer(writer)!=10003:return 403,None
            nonce=secrets.token_hex(16);writer.write(nonce.encode());await writer.drain()
            path,proof=json.loads(await reader.readline());payload=(await reader.readline()).removesuffix(b"\n")
            if path not in {PREFIX+x for x in ACTIONS}:return 404,None
            if not hmac.compare_digest(proof,peer_proof(bytes.fromhex(secret("orders-peer")),nonce,path,"",payload)):
                return 403,None
            uid,body=json.loads(payload)
            if type(uid) is not int or uid<=0 or type(body) is not dict:return 400,None
            try:
                async with pool.acquire() as conn:
                    async with conn.transaction(readonly=True):
                        assert await conn.fetchval("SHOW transaction_read_only")=="on"
                        data=await procurement.operation(conn,uid,path.removeprefix(PREFIX),body,from_portal=True)
                result=(200,{"data":data})
            except procurement.OrderError as exc:result=(exc.status,{"error":str(exc)})
            except (ValueError,KeyError,TypeError,UnicodeError,RecursionError):result=(400,{"error":"Проверьте заполнение формы."})
            while Path("/tmp/pause").exists():
                Path("/tmp/waiting").touch();await asyncio.sleep(.025)
            return result
        async def handle(reader,writer):
            try:
                async with asyncio.timeout(5):
                    try:result=await dispatch(reader,writer)
                    except (ValueError,TypeError,RecursionError):result=(400,None)
                    except asyncpg.PostgresError:result=(503,None)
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
