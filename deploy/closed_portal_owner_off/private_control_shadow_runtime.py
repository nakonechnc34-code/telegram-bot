#!/usr/bin/env python3
"""Private bounded CONTROL peer. No portal listener, login, provider or DB writes.

Only a protected root-approved receipt can start this shadow. No fixture flag,
no default password, no fallback DSN. Stop automatically at receipt expiry.
"""
import asyncio,hashlib,hmac,json,os,re,signal,stat,sys
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
UID,GID,PORTAL_UID=10005,11005,19002
PG=Path("/mnt/wokker-db-secure/socket")
SOCKET=Path("/ctrl/read.sock")
RECEIPT=Path("/run/wokker-control-peer-receipt")
ROLE="wokker_control_read"
SOURCE_BLOBS={
 "routes/portal_control.py":"bb00122766981456eb5dbc8d748d44434073ef51",
 "routes/control.py":"2d39d62c9e7d103752ba13e3adda9ad5e3e21126",
 "routes/portal_access.py":"48f8418911601ab9be2c978944fcf8c199ecc000",
 "utils/portal_policy.py":"8bdd7ead159413a032d7f080b7c7c6b0b2c480f7",
 "utils/sales_restaurant_status.py":"52a2d7112f28cfcf36e423a3676f825ee8b6c28d",
 "routes/portal_session.py":"45e59e61e0b6f602169043449d5d042b2612b739",
 "utils/native_employee_pilot.py":"13f17b4e361abbac2cc028a33fb6d2c17f01b1a3",
 "config.py":"5346cc8352154d1ceaededa95de95af77817abd2",
 "db.py":"ead9cac90ac5aa7fd89351277f57a0f36d6dffdc"
}
PIN_FILES=("employee_control_mount.py","employee_control_peer_runtime.py","employee_control_public_usage_exact_callable_receipt.sql","private_control_shadow_runtime.py")
KEYS=set("format approval_pin plan_pin target_db_oid target_system_id pg_socket_identity hba_sha256 ident_sha256 acl_sha256 public_digest view_digest source_sha256 key_sha256 created_at expires_at shadow_only public_ingress business_writes provider_calls".split())
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):return type(v)is str and re.fullmatch(r"[a-f0-9]{64}",v) is not None and v!="0"*64
def gitblob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()
def date(s):
    v=datetime.fromisoformat(s);need(v.utcoffset()==timedelta(0));return v
def pairs(xs):
    d=dict(xs);need(len(d)==len(xs));return d
def protected(path,size):
    need(path==path.resolve() and path.parent==RECEIPT)
    fd=os.open(path,os.O_NOFOLLOW|os.O_RDONLY)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno());need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_gid==GID and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o440 and 0<s.st_size<=size)
        b=f.read(size+1);need(len(b)==s.st_size);return b
def socket_identity():
    d=PG.lstat();s=(PG/".s.PGSQL.55432").lstat()
    need(PG.resolve()==PG and stat.S_ISDIR(d.st_mode) and stat.S_ISSOCK(s.st_mode) and d.st_uid==s.st_uid and stat.S_IMODE(s.st_mode)==0o777)
    return dict(dir_device=d.st_dev,dir_inode=d.st_ino,dir_uid=d.st_uid,dir_gid=d.st_gid,socket_device=s.st_dev,socket_inode=s.st_ino,socket_uid=s.st_uid,socket_gid=s.st_gid)
def receipt(now):
    need((os.geteuid(),os.getegid())==(UID,GID) and set(os.getgroups())<={GID})
    d=RECEIPT.lstat();need(RECEIPT.resolve()==RECEIPT and stat.S_ISDIR(d.st_mode) and d.st_uid==0 and d.st_gid==GID and stat.S_IMODE(d.st_mode)==0o750)
    raw=protected(RECEIPT/"receipt.json",16384);v=json.loads(raw,object_pairs_hook=pairs)
    need(type(v)is dict and set(v)==KEYS and v["format"]=="WOKKER_CONTROL_PRIVATE_SHADOW_V1"
      and v["shadow_only"] is True and v["public_ingress"] is v["business_writes"] is v["provider_calls"] is False
      and all(pin(v[k]) for k in ("approval_pin","plan_pin","hba_sha256","ident_sha256","acl_sha256","public_digest","view_digest","key_sha256"))
      and v["approval_pin"]!=v["plan_pin"] and type(v["target_db_oid"])is int and v["target_db_oid"]>0
      and re.fullmatch(r"[1-9][0-9]{0,19}",v["target_system_id"]) and socket_identity()==v["pg_socket_identity"])
    need(date(v["created_at"])<=now<date(v["expires_at"])<=date(v["created_at"])+timedelta(minutes=10))
    need(type(v["source_sha256"])is dict and set(v["source_sha256"])==set(PIN_FILES))
    for name in PIN_FILES:
        p=HERE/name;need(p.resolve()==p and p.is_file() and pin(v["source_sha256"][name]) and sha(p.read_bytes())==v["source_sha256"][name])
    for name,want in SOURCE_BLOBS.items():
        p=ROOT/name;need(p.resolve()==p and p.is_file() and gitblob(p.read_bytes())==want)
    key=protected(RECEIPT/"hmac.key",32);need(len(key)==32 and len(set(key))>=8 and sha(key)==v["key_sha256"])
    return v,key
def output_dir():
    d=SOCKET.parent.lstat()
    need(SOCKET.parent.resolve()==SOCKET.parent and stat.S_ISDIR(d.st_mode) and (d.st_uid,d.st_gid)==(UID,PORTAL_UID)
      and stat.S_IMODE(d.st_mode)==0o2710 and not os.path.lexists(SOCKET))
def prepare_imports():
    # Fixed local role only, dummy ADMIN_PASSWORD is not an account secret.
    # No loaded dotenv/private credentials or alternate libpq connection parameters.
    for k in ("DATABASE_URL","ADMIN_PASSWORD","PGPASSWORD","PGPASSFILE","PGSERVICE","PGSERVICEFILE","PGOPTIONS","PGHOST","PGHOSTADDR","PGPORT","PGUSER","PGDATABASE","BOT_TOKEN","VAPID_PRIVATE_KEY"):
        need(not os.environ.get(k))
    os.environ["PYTHON_DOTENV_DISABLED"]="1"
    os.environ["DATABASE_URL"]="postgresql://wokker_control_read@/postgres?host=/mnt/wokker-db-secure/socket&port=55432"
    os.environ["ADMIN_PASSWORD"]="private-control-disabled-entrypoint"
    sys.path.insert(0,str(ROOT))
async def run():
    now=datetime.now(timezone.utc);v,key=receipt(now);output_dir();prepare_imports()
    import asyncpg
    from deploy.closed_portal_owner_off.employee_control_peer_runtime import ReaderBinding,verified_reader,handle
    from deploy.closed_portal_owner_off.employee_control_mount import LIMIT
    binding=ReaderBinding(v["target_db_oid"],v["public_digest"],v["view_digest"])
    pool=await asyncpg.create_pool(host=str(PG),port=55432,database="postgres",user=ROLE,password=None,passfile="/dev/null",
      min_size=1,max_size=2,timeout=3,command_timeout=5,
      server_settings={"statement_timeout":"4500","lock_timeout":"1000","application_name":"wokker-control-read-shadow"})
    server=None;identity=None;tasks=set()
    try:
        async with pool.acquire() as conn:
            async with conn.transaction(isolation="repeatable_read",readonly=True):
                await verified_reader(conn,binding)
        async def bounded(reader,writer):
            t=asyncio.current_task();tasks.add(t)
            try:
                if len(tasks)>4 or datetime.now(timezone.utc)>=date(v["expires_at"]):return
                await handle(pool,binding,key,reader,writer)
            finally:
                writer.close()
                try:await writer.wait_closed()
                except Exception:pass
                tasks.discard(t)
        server=await asyncio.start_unix_server(bounded,path=str(SOCKET),limit=LIMIT,backlog=8,start_serving=False)
        identity=SOCKET.lstat();need(stat.S_ISSOCK(identity.st_mode) and (identity.st_uid,identity.st_gid)==(UID,PORTAL_UID))
        os.chmod(SOCKET,0o660);need(stat.S_IMODE(SOCKET.lstat().st_mode)==0o660)
        await server.start_serving()
        stop=asyncio.Event()
        for sig in (signal.SIGTERM,signal.SIGINT):asyncio.get_running_loop().add_signal_handler(sig,stop.set)
        print("CONTROL_PRIVATE_SHADOW_PEER_READY_NO_PUBLIC",flush=True)
        try:await asyncio.wait_for(stop.wait(),max(0,(date(v["expires_at"])-datetime.now(timezone.utc)).total_seconds()))
        except asyncio.TimeoutError:pass
    finally:
        if server is not None:server.close();await server.wait_closed()
        for t in list(tasks):t.cancel()
        if tasks:await asyncio.gather(*tasks,return_exceptions=True)
        await pool.close()
        if identity is not None and os.path.lexists(SOCKET):
            s=SOCKET.lstat()
            if stat.S_ISSOCK(s.st_mode) and (s.st_dev,s.st_ino)==(identity.st_dev,identity.st_ino):SOCKET.unlink()
if __name__=="__main__":
    try:
        need(len(sys.argv)==2 and sys.argv[1]=="--approved-private-shadow")
        asyncio.run(run())
    except BaseException:
        print("HOLD_CONTROL_PRIVATE_SHADOW_RUNTIME",flush=True);raise SystemExit(78) from None
