#!/usr/bin/env python3
"""Separate network-none Sales historical worker. OFF until exact host approval.

Nothing is done at import. No provider, web ingress, writes or legacy app
startup. Root-managed immutable source/receipt/HMAC mounts, native UID peer.
"""
import argparse,asyncio,hashlib,json,os,re,signal,stat,sys
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import asyncpg
from legacy_reader import Reader,Boundary,ROLE,pin,need,strict_json
from native_gateway import Worker
from current_source import CurrentStore
UID,GID,PORTAL_UID=10008,11008,19002
PG=Path("/mnt/wokker-db-secure/socket")
SOCKET=Path("/run/wokker-sales-full-reader/reader.sock")
SOURCE=Path("/sales-legacy-source")
RECEIPT=Path("/run/sales-full-reader-proof/runtime.json")
BOUNDARY=Path("/run/sales-full-reader-proof/historical-boundary.json")
KEY=Path("/run/sales-full-reader-proof/peer.key")
VIEW_DIGEST="a55557ee3ac8776009d6d486228ec34a75f565341cddd144c5cca513953d5f81"
FILES={"private_reader_runtime.py","legacy_reader.py","native_gateway.py","current_source.py"}
CURRENT_ROOT=Path("/sales-core-normalized-reader")
FORMAT="WOKKER_SALES_FULL_PRIVATE_READER_RUNTIME_V1"
def sha(b):return hashlib.sha256(b).hexdigest()
def raw(p,maxsize,group=None,mode=None):
    p=Path(p);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(m.st_uid==0 and m.st_nlink==1 and stat.S_ISREG(m.st_mode) and not m.st_mode&0o022 and 0<m.st_size<=maxsize)
        if group is not None:need(m.st_gid==group)
        if mode is not None:need(stat.S_IMODE(m.st_mode)==mode)
        b=f.read(maxsize+1);need(len(b)==m.st_size);return b
def validate(receipt,boundary,key,files):
    r=strict_json(receipt);b=strict_json(boundary)
    need(type(r)is dict and set(r)=={"format","source_head","code_sha256","historical_boundary_sha256","peer_key_sha256","view_digest","reader_uid","reader_gid","portal_uid","database_oid","target_system_identifier","approval_reference","provider_calls","business_writes","publication_allowed","current_source_mode"})
    need(r["format"]==FORMAT and re.fullmatch(r"[a-f0-9]{40}",r["source_head"]) is not None
       and r["reader_uid"]==UID and r["reader_gid"]==GID and r["portal_uid"]==PORTAL_UID and r["database_oid"]==5
       and r["target_system_identifier"]=="7725413652487463386" and r["view_digest"]==VIEW_DIGEST
       and type(r["approval_reference"])is str and re.fullmatch(r"[A-Za-z0-9_.:-]{8,160}",r["approval_reference"]) is not None
       and r["provider_calls"] is r["business_writes"] is r["publication_allowed"] is False and r["current_source_mode"] in ("OFF","IMMUTABLE_POINTER_V1")
       and type(r["code_sha256"])is dict and set(r["code_sha256"])==FILES and set(files)==FILES and all(pin(r["code_sha256"][f]) and sha(files[f])==r["code_sha256"][f] for f in FILES)
       and pin(r["historical_boundary_sha256"]) and sha(boundary)==r["historical_boundary_sha256"]
       and len(key)==32 and pin(r["peer_key_sha256"]) and sha(key)==r["peer_key_sha256"])
    need(type(b)is dict and b.get("version")==1 and b.get("source_query_git_blob")=="d26d43ce53ac9ad1fb727bc22fa52ce61a2906d5"
       and b.get("protected_groups")==7 and b.get("configuration_plan_groups")==5
       and b.get("target_database")=="postgres" and b.get("target_database_oid")==5 and b.get("target_system_identifier")==r["target_system_identifier"]
       and b.get("target_server_version")=="17.12" and b.get("certified_through")=="2026-12-29"
       and b.get("refill_excluded_dates")==["2026-12-30","2026-12-31"]
       and b.get("proves_every_day_complete") is b.get("fresh_current_qualified") is b.get("publication_allowed") is False)
    if b.get("kind")=="SALES_RESTORED_HISTORICAL_BOUNDARY_V1_OFF":
        need(b.get("focus_query_git_blob")=="adda0171f442b7481858c7d8fbca68b7eea360d7" and all(pin(b.get(x)) for x in ("source_protected_receipt_sha256","target_protected_receipt_sha256","source_focus_receipt_sha256","target_focus_receipt_sha256")) and b.get("historical_copy_parity_only") is True)
        assurance="EXACT_SAVED_PARITY"
    elif b.get("kind")=="RESTORED_LOCAL_HISTORY_PRIOR_PARITY_REPORTED_RAW_RECEIPTS_MISSING":
        need(b.get("prior_report_id")=="Sentinel_5d1dde1ab448819187717612b305256a" and all(pin(b.get(x)) for x in ("local_target_receipt_sha256","continuity_review_sha256"))
            and b.get("historical_copy_parity_only") is b.get("raw_source_receipts_available") is b.get("source_target_machine_verified") is False
            and b.get("prior_parity_reported") is b.get("local_target_aggregate_verified") is True)
        assurance="LOCAL_RESTORED_PRIOR_REPORT_ONLY"
    else:raise RuntimeError("HOLD_HISTORY_AUTHORITY")
    return r,Boundary(date.fromisoformat(b["certified_through"]),r["historical_boundary_sha256"],assurance)
def environment():
    need(os.geteuid()==UID and os.getegid()==GID and set(os.getgroups())<={GID})
    status=dict(line.split(":",1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    need(int(status["CapEff"].strip(),16)==0 and status["NoNewPrivs"].strip()=="1")
    need({p.name for p in Path("/sys/class/net").iterdir()}=={"lo"})
    d=SOCKET.parent.lstat();need(SOCKET.parent.resolve()==SOCKET.parent and stat.S_ISDIR(d.st_mode) and d.st_uid==UID and d.st_gid==PORTAL_UID and stat.S_IMODE(d.st_mode)==0o2750
        and not SOCKET.exists())
    p=PG.lstat();q=(PG/".s.PGSQL.55432").lstat();need(PG.resolve()==PG and stat.S_ISDIR(p.st_mode) and stat.S_ISSOCK(q.st_mode))
@asynccontextmanager
async def factory():
    c=await asyncpg.connect(host=str(PG),port=55432,user=ROLE,database="postgres",timeout=3,command_timeout=8,
        server_settings={"application_name":"wokker-sales-full-read-private"})
    try:yield c
    finally:await c.close(timeout=3)
async def run():
    environment()
    key=raw(KEY,32,GID,0o440);r,b=validate(raw(RECEIPT,65536,GID,0o440),raw(BOUNDARY,65536,GID,0o440),key,{f:raw(HERE/f,100000) for f in FILES})
    reader=Reader(SOURCE,factory,b,db_oid=r["database_oid"],view_digest=r["view_digest"],current_store=CurrentStore(CURRENT_ROOT) if r["current_source_mode"]=="IMMUTABLE_POINTER_V1" else None)
    await reader.verify_startup()
    os.umask(0o007)
    worker=Worker(reader,key,PORTAL_UID)
    server=await asyncio.start_unix_server(worker.handle,path=str(SOCKET),backlog=8)
    try:
        os.chmod(SOCKET,0o660);s=SOCKET.lstat()
        need(stat.S_ISSOCK(s.st_mode) and s.st_uid==UID and s.st_gid==PORTAL_UID and stat.S_IMODE(s.st_mode)==0o660)
        stop=asyncio.Event();loop=asyncio.get_running_loop()
        for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,stop.set)
        print("SALES_FULL_READ_PRIVATE_PEER_READY",r["view_digest"],flush=True)
        await stop.wait()
    finally:
        server.close();await server.wait_closed()
        try:
            q=SOCKET.lstat()
            if stat.S_ISSOCK(q.st_mode) and q.st_uid==UID and q.st_gid==PORTAL_UID:SOCKET.unlink()
        except FileNotFoundError:pass
if __name__=="__main__":
    try:asyncio.run(run())
    except BaseException:print("HOLD_SALES_FULL_PRIVATE_READER",flush=True);raise SystemExit(78) from None
