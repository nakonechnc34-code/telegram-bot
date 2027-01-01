"""Read-only central snapshot service; no iiko client, SQL, or live fetch.
Same-host private Unix IPC, SO_PEERCRED, exact root-minted scope and existing
qualified immutable V2 reader. OFF unless explicitly staged and launched.
"""
from pathlib import Path
from datetime import datetime,date,timedelta,timezone
from zoneinfo import ZoneInfo
import hashlib,importlib.util,json,os,re,socket,stat,struct,sys
API_UID=10010
READER_GID=11008
IPC_GID=11010
SOURCE_ROOT=Path("/mnt/wokker-db-secure/sales-core-normalized-reader-v1")
SOCKET=Path("/run/wokker-core-read-api/snapshot.sock")
ADAPTER_SHA="b2cb091598b7fad886019d92655650a333ef09a0080f35e6b2f92fa688067795"
MSK=ZoneInfo("Europe/Moscow")
FULL={"revenue":"PRESENT","hourly_checks_discount":"MATCHED_INDEPENDENT_HOURS","payment_checks":"MATCHED_ALL_PAYMENT_ROWS"}
FIELDS={"revenue":("opening_hour","payment_method","total_amount"),"hourly_checks_discount":("opening_hour","payment_method","iiko_hour_checks_contribution","iiko_hour_discount_contribution"),"payment_checks":("opening_hour","payment_method","iiko_verified_payment_checks")}
KEY=re.compile("[A-Za-z0-9А-Яа-яЁё_-]{1,100}")
REF=re.compile("[A-Za-z0-9_.:-]{8,160}")
SHA=re.compile("[a-f0-9]{64}")
REQUEST_MAX=8192
RESPONSE_MAX=4*1024*1024
def need(v):
    if not v:raise ValueError("DENIED")
def enc(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sha(v):return hashlib.sha256(v).hexdigest()
def decode(raw):
    def pairs(xs):d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("DENIED")))
def scope(q):
    need(type(q)is dict and set(q)=={"format","source_root","adapter_sha256","approval_reference","modules","provider_calls","business_writes"}
      and q["format"]=="WOKKER_CORE_READ_SCOPE_V1" and q["source_root"]==str(SOURCE_ROOT) and q["adapter_sha256"]==ADAPTER_SHA
      and type(q["approval_reference"])is str and REF.fullmatch(q["approval_reference"]) and q["provider_calls"] is q["business_writes"] is False)
    mods=q["modules"];need(type(mods)is list and 1<=len(mods)<=32);by={}
    for m in mods:
        need(type(m)is dict and set(m)=={"module","uid","gid","keys","metrics","max_days","max_cells","allow_stale","max_current_age_seconds"}
          and type(m["module"])is str and re.fullmatch("[a-z][a-z0-9_-]{1,40}",m["module"])
          and type(m["uid"])is type(m["gid"])is int and 10000<=m["uid"]<=60000 and 10000<=m["gid"]<=60000 and m["uid"] not in (API_UID,10011) and m["gid"]!=10011)
        ident=(m["uid"],m["gid"]);need(ident not in by and m["module"] not in {x["module"] for x in by.values()})
        for v in (m["keys"],m["metrics"]):need(type(v)is list and len(v)==len(set(v)))
        need(0<len(m["keys"])<=14 and all(type(k)is str and KEY.fullmatch(k) for k in m["keys"]) and 0<len(m["metrics"])<=3 and set(m["metrics"])<=set(FULL))
        need(type(m["max_days"])is int and 1<=m["max_days"]<=31 and type(m["max_cells"])is int and 1<=m["max_cells"]<=128
          and type(m["allow_stale"])is bool and type(m["max_current_age_seconds"])is int and 60<=m["max_current_age_seconds"]<=1800)
        by[ident]=m
    return by
def request(raw,policy,peer):
    need(type(raw)is bytes and 0<len(raw)<=REQUEST_MAX and peer in policy)
    m=policy[peer];q=decode(raw)
    need(type(q)is dict and set(q)=={"version","operation","request_id","restaurant_keys","dates","metrics","allow_stale"} and q["version"]==1 and q["operation"]=="READ_SNAPSHOT"
      and type(q["request_id"])is str and REF.fullmatch(q["request_id"]) and type(q["allow_stale"])is bool and (not q["allow_stale"] or m["allow_stale"]))
    for v,n in ((q["restaurant_keys"],14),(q["dates"],m["max_days"]),(q["metrics"],3)):
        need(type(v)is list and 1<=len(v)<=n and all(type(x)is str for x in v) and len(v)==len(set(v)))
    need(set(q["restaurant_keys"])<=set(m["keys"]) and set(q["metrics"])<=set(m["metrics"]) and all(date.fromisoformat(x).isoformat()==x for x in q["dates"]))
    need(len(q["restaurant_keys"])*len(q["dates"])*len(q["metrics"])<=m["max_cells"])
    return q,m
def timestamp(v):
    d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0) and d.isoformat()==v);return d
def reference(s,k,d,metric):
    # Existing immutable parser has already validated index, roster, links,
    # receipt chain and each generation's metric/row consistency.
    if hasattr(s,"index"):
        cell=s.index["days"].get(d,{}).get(k,{}).get(metric)
        if cell is None:return None,None
        return cell["latest"],cell["last_known"]
    point=s.points.get((k,d))
    if point is None:return None,None
    ref=dict(generation=s.generation,observed_at=s.completed.isoformat(),coverage=point["coverage"][metric])
    return ref,ref if ref["coverage"]==FULL[metric] else None
def source(s,ref,k,d,metric):
    if hasattr(s,"loader"):g=s.loader(ref["generation"])
    else:g=s
    need(g.generation==ref["generation"] and g.names==s.names and (k,d) in g.points and timestamp(ref["observed_at"])==g.completed and g.points[k,d]["coverage"][metric]==ref["coverage"])
    return g
def cell(s,k,d,metric,allow_stale,max_age,now):
    base=dict(restaurant_key=k,business_day=d,metric=metric,coverage="UNKNOWN_NO_SOURCE",status="UNAVAILABLE",generation=None,observed_at=None,rows=None,last_known_used=False)
    if k not in s.names:return base
    latest,last=reference(s,k,d,metric)
    if latest is None:return base
    # Always make latest coverage explicit, including when a separate
    # authorized last-known projection is returned for context.
    base.update(coverage=latest["coverage"],generation=latest["generation"],observed_at=latest["observed_at"])
    latest_source=source(s,latest,k,d,metric)
    if latest_source.completed>now:return dict(base,status="UNAVAILABLE_CLOCK")
    chosen=latest;g=latest_source;fallback=False
    if latest["coverage"]!=FULL[metric]:
        if not allow_stale or last is None:return base
        need(last["coverage"]==FULL[metric] and timestamp(last["observed_at"])<=timestamp(latest["observed_at"]))
        chosen=last;g=source(s,last,k,d,metric);fallback=True
    if g.completed>now:return dict(base,status="UNAVAILABLE_CLOCK")
    business=date.fromisoformat(d);today=now.astimezone(MSK).date()
    if business>today:return dict(base,status="UNAVAILABLE")
    if fallback:status="STALE_LAST_KNOWN"
    elif business<today:status="ARCHIVED"
    else:
        observed=g.observed.astimezone(MSK);started=g.started.astimezone(MSK);current=now.astimezone(MSK)
        fresh=now-g.completed<=timedelta(seconds=max_age) and observed.date()==started.date()==business and observed.hour==started.hour==current.hour
        status="FRESH" if fresh else "STALE"
        if not fresh and not allow_stale:return dict(base,status="STALE_UNAVAILABLE")
    point=g.points[k,d];need(point["coverage"][metric]==FULL[metric] and type(point["rows"])is list)
    rows=[{f:row[f] for f in FIELDS[metric]} for row in point["rows"]]
    return dict(base,status=status,generation=g.generation,observed_at=g.completed.isoformat(),rows=rows,last_known_used=fallback,source_coverage=chosen["coverage"],source_authority=g.authority,revenue_observed_not_before=g.started.isoformat(),metric_completion_observed_at=g.observed.isoformat(),completion_receipt_time=g.completed.isoformat())
def answer(store,q,m,now):
    need(now.utcoffset()==timedelta(0))
    for _ in range(2):
        digest,s=store.load()
        cells=[cell(s,k,d,x,q["allow_stale"],m["max_current_age_seconds"],now) for k in q["restaurant_keys"] for d in q["dates"] for x in q["metrics"]]
        response=dict(version=1,request_id=q["request_id"],status="OK",module=m["module"],snapshot_generation=s.generation,snapshot_pointer_sha256=digest,received_at=now.isoformat(),cells=cells,provider_calls=False,business_writes=False,unknown_is_zero=False,implicit_last_known=False)
        if store.same(digest):
            if len(enc(response))>RESPONSE_MAX:return unavailable(q,"UNAVAILABLE_RESPONSE_TOO_LARGE")
            return response
    return unavailable(q,"UNAVAILABLE_SNAPSHOT_CHANGED")
def unavailable(q,status="UNAVAILABLE"):
    return dict(version=1,request_id=q["request_id"],status=status,cells=[],provider_calls=False,business_writes=False,unknown_is_zero=False)
def handle(store,raw,policy,peer,now):
    try:q,m=request(raw,policy,peer)
    except Exception:return dict(version=1,status="DENIED",provider_calls=False,business_writes=False)
    try:return answer(store,q,m,now)
    except Exception:return unavailable(q)
def protected_file(path,owner,gid,mode,limit):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==owner and m.st_gid==gid and stat.S_IMODE(m.st_mode)==mode and m.st_nlink==1 and 0<m.st_size<=limit)
        raw=f.read(limit+1);need(len(raw)==m.st_size);return raw
def load_policy(path,digest):
    need(type(digest)is str and SHA.fullmatch(digest))
    raw=protected_file(path,0,IPC_GID,0o440,65536);need(sha(raw)==digest);q=decode(raw);need(enc(q)==raw);return scope(q)
def load_adapter(path):
    raw=protected_file(path,0,0,0o444,1000000);need(sha(raw)==ADAPTER_SHA)
    spec=importlib.util.spec_from_file_location("pinned_core_snapshot_reader",path);m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m);return m
def recv_request(c):
    b=bytearray()
    while len(b)<=REQUEST_MAX:
        x=c.recv(min(4096,REQUEST_MAX+1-len(b)))
        if not x:break
        b.extend(x)
        if b.endswith(b"\n"):break
    need(b.endswith(b"\n") and b.count(b"\n")==1 and 1<len(b)<=REQUEST_MAX)
    return bytes(b[:-1])
def serve(policy_file,policy_pin,adapter_file):
    need(os.getuid()==os.geteuid()==API_UID and os.getgid()==os.getegid()==IPC_GID and set(os.getgroups())<={READER_GID,IPC_GID} and sys.flags.isolated and sys.flags.dont_write_bytecode
      and {n for _,n in socket.if_nameindex()}=={"lo"} and not Path("/var/run/docker.sock").exists() and os.statvfs(SOURCE_ROOT).f_flag&os.ST_RDONLY)
    p=SOCKET.parent;st=p.lstat();need(p.resolve()==p and stat.S_ISDIR(st.st_mode) and st.st_uid==API_UID and st.st_gid==IPC_GID and stat.S_IMODE(st.st_mode)==0o2710 and not os.path.lexists(SOCKET))
    load_policy(policy_file,policy_pin);adapter=load_adapter(adapter_file);store=adapter.CurrentStore(SOURCE_ROOT)
    os.umask(0o007)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(str(SOCKET));os.chmod(SOCKET,0o660);st=SOCKET.lstat();need(st.st_uid==API_UID and st.st_gid==IPC_GID and stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode)==0o660)
        listener.listen(16);print("CORE_SNAPSHOT_READ_API_READY_NO_PROVIDER",flush=True)
        while True:
            c,_=listener.accept()
            with c:
                c.settimeout(2)
                try:
                    pid,uid,gid=struct.unpack("3i",c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));need(pid>0)
                    policy=load_policy(policy_file,policy_pin)
                    if (uid,gid) not in policy:response=dict(version=1,status="DENIED",provider_calls=False,business_writes=False)
                    else:response=handle(store,recv_request(c),policy,(uid,gid),datetime.now(timezone.utc))
                    c.sendall(enc(response)+b"\n")
                except Exception:continue
if __name__=="__main__":
    if len(sys.argv)==1:print("CORE_SNAPSHOT_READ_API_OFF")
    else:
        try:need(len(sys.argv)==5 and sys.argv[1]=="--serve");serve(*sys.argv[2:])
        except BaseException:print("CORE_SNAPSHOT_READ_API_HOLD_NO_PROVIDER",flush=True);raise SystemExit(78) from None
