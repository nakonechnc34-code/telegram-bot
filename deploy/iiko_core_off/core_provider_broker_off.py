"""Root-local provider ticket broker, OFF.
No provider network. Fresh actual core perimeter + isolated read-only PG claim
before durable one-use signed ticket. Relay integration and root deployment
approval are separate; running this file without --serve does nothing.
"""
from pathlib import Path
from datetime import datetime,timezone,timedelta
from uuid import UUID
import hashlib,importlib.util,json,os,re,socket,stat,struct,subprocess,sys
PERIMETER_SHA="33a61a6d6d953a4284ed617e678ebdc5933c6f0d5fc7ff2f90ed2b8badb8d95b"
PERIMETER_PATH=Path(__file__).absolute().with_name("core_provider_perimeter_off.py")
if PERIMETER_PATH.resolve()!=PERIMETER_PATH or hashlib.sha256(PERIMETER_PATH.read_bytes()).hexdigest()!=PERIMETER_SHA:raise ValueError("HOLD")
_spec=importlib.util.spec_from_file_location("pinned_provider_perimeter",PERIMETER_PATH);p=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(p)
DB="wokker_iiko_qualification"
SOCK=Path("/run/wokker-core-provider-broker/permit.sock")
ENV={"PATH":"/usr/bin:/bin","LC_ALL":"C","DOCKER_HOST":"unix:///var/run/docker.sock"}
def need(v):
    if not v:raise ValueError("HOLD")
def now():return datetime.now(timezone.utc)
def decode(raw):
    def pairs(xs):d=dict(xs);need(len(d)==len(xs));return d
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("HOLD")))
def read_protected(path,uid,gid,mode,limit):
    x=Path(path);need(x.is_absolute() and x.resolve()==x)
    fd=os.open(x,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==uid and m.st_gid==gid and stat.S_IMODE(m.st_mode)==mode and m.st_nlink==1 and 0<m.st_size<=limit)
        data=f.read(limit+1);need(len(data)==m.st_size);return data
def directory(x,uid,gid,mode):
    x=Path(x);m=x.lstat();need(x.is_absolute() and x.resolve()==x and stat.S_ISDIR(m.st_mode) and m.st_uid==uid and m.st_gid==gid and stat.S_IMODE(m.st_mode)==mode);return x
def canonical(x):
    v=Path(x);need(v.is_absolute() and v.resolve(strict=True)==v);return str(v)
def config(q):
    fields={"format","perimeter","ledger_identity","relay_uid","relay_gid","docker_cli_dir","socket_path","key_file","journal_dir","approval_reference"}
    need(type(q)is dict and set(q)==fields and q["format"]=="WOKKER_PROVIDER_BROKER_CONFIG_V1" and q["socket_path"]==str(SOCK)
      and type(q["approval_reference"])is str and re.fullmatch("[A-Za-z0-9_:.~-]{10,160}",q["approval_reference"]))
    policy=p.policy(q["perimeter"])
    # This first executable adapter accepts network-none peers only.
    # An internal bridge requires an independently implemented firewall reader.
    need(policy["internal_networks"]=={} and type(q["relay_uid"])is type(q["relay_gid"])is int and 10000<=q["relay_uid"]<=65534 and 10000<=q["relay_gid"]<=65534 and q["relay_uid"]!=10011 and q["relay_gid"]!=10011)
    identity=q["ledger_identity"];need(type(identity)is dict and set(identity)=={"database_oid","system_identifier","socket_path","device","inode","socket_uid"})
    need(type(identity["database_oid"])is int and identity["database_oid"]>0 and type(identity["system_identifier"])is str and re.fullmatch("[0-9]{10,24}",identity["system_identifier"])
      and type(identity["device"])is type(identity["inode"])is int and min(identity["device"],identity["inode"])>0 and identity["socket_uid"]==999
      and p.sha(identity)==policy["ledger_identity_sha256"])
    protected=[p.path(x) for x in policy["protected_paths"]]
    for x in (identity["socket_path"],q["key_file"],q["journal_dir"],str(SOCK.parent)):
        z=p.path(x);need(any(z==v or v in z.parents for v in protected))
    p.path(q["docker_cli_dir"])
    return q
def load_config(path,pin):
    p.pin(pin);raw=read_protected(path,0,0,0o400,65536);need(p.sha(decode(raw))==pin and p.enc(decode(raw))==raw);return config(decode(raw))
def profile(row):
    # Stable central security digest, not one of the unrelated sibling IDs.
    return dict(id=row["Id"],name=row["Name"],image=row["Image"],profile_sha256=p.sha(dict(config=row["Config"],host=row["HostConfig"],mounts=sorted(row["Mounts"],key=lambda x:x["Destination"]),networks=(row.get("NetworkSettings") or {}).get("Networks"))))
class Actual:
    def __init__(self,q):
        self.q=config(q);cli=Path(q["docker_cli_dir"]);need(cli.resolve()==cli and cli.is_dir() and cli.stat().st_uid==0 and not cli.stat().st_mode&0o022)
        self.args=["/usr/bin/docker","--config",str(cli),"--host","unix:///var/run/docker.sock"]
    def cmd(self,*args,limit=8_000_000):
        z=subprocess.run(self.args+list(args),env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=4)
        need(z.returncode==0 and len(z.stdout)<=limit);return z.stdout
    def ids(self):
        rows=self.cmd("ps","-q","--no-trunc",limit=16384).decode("ascii").splitlines();need(len(rows)<=130 and len(set(rows))==len(rows))
        for x in rows:p.pin(x)
        return set(rows)
    def inspect(self):
        need(os.geteuid()==0)
        for _ in range(2):
            before=self.ids();expect=self.q["perimeter"]["central"];by={name:expect[name]["id"] for name in expect};need(set(by.values())<=before)
            central={};others=[];volumes={}
            for cid in sorted(before):
                rows=decode(self.cmd("inspect",cid));need(type(rows)is list and len(rows)==1);row=rows[0];need(row["Id"]==cid and row["State"]["Running"] is True)
                k=next((k for k,v in by.items() if v==cid),None)
                if k is not None:central[k]=profile(row);continue
                ident=row["Config"]["User"];need(type(ident)is str and re.fullmatch("[1-9][0-9]*:[1-9][0-9]*",ident));uid,gid=map(int,ident.split(":"))
                need(uid!=self.q["relay_uid"] and gid!=self.q["relay_gid"] and all(str(g)!=str(self.q["relay_gid"]) for g in (row["HostConfig"].get("GroupAdd") or [])))
                for m in row["Mounts"]:
                    if m["Type"]=="bind":need(canonical(m["Source"])==m["Source"])
                    if m["Type"]=="volume":
                        n=m["Name"]
                        if n not in volumes:
                            vv=decode(self.cmd("volume","inspect",n,limit=65536));need(type(vv)is list and len(vv)==1 and vv[0]["Name"]==n)
                            v=vv[0];need(v["Driver"]=="local" and v["Scope"]=="local");opt=v.get("Options") or {}
                            if opt:need(set(opt)=={"type","o","device"} and opt["type"]=="none" and opt["o"]=="bind");device=canonical(opt["device"])
                            else:device=None;need(canonical(m["Source"])==m["Source"])
                            volumes[n]=dict(driver="local",scope="local",device=device)
                others.append(row)
            if self.ids()==before:return p.evaluate(self.q["perimeter"],central,others,volumes,{},now())
        raise ValueError("HOLD")
    def claim(self):
        q=self.q;policy=q["perimeter"];i=q["ledger_identity"];sock=Path(i["socket_path"]);st=sock.lstat()
        need(sock.resolve()==sock and stat.S_ISSOCK(st.st_mode) and (st.st_dev,st.st_ino,st.st_uid)==(i["device"],i["inode"],i["socket_uid"]))
        ac=p.uid(policy["account"]);rev=p.uid(policy["revision"]);fp=p.pin(policy["credential_fingerprint"]);pin=p.pin(policy["standing_policy_sha256"]);oid=i["database_oid"];sid=i["system_identifier"]
        sql=f"""BEGIN READ ONLY;SET LOCAL search_path=pg_catalog;SET LOCAL statement_timeout='1000ms';SET LOCAL lock_timeout='500ms';SET LOCAL TIME ZONE 'UTC';
SELECT jsonb_build_object('account',a.account::text,'revision',a.revision::text,'request',a.request::text,'owner',a.owner::text,'method',t.method,'state',t.state,'lease_until',a.lease_until,'limited_recorded',t.limited_recorded,'standing_policy_sha256','{pin}')
FROM wokker_iiko_admission.account a JOIN wokker_iiko_admission.attempt t ON t.account=a.account AND t.request=a.request AND t.owner=a.owner
WHERE current_database()='{DB}' AND current_user='postgres' AND inet_server_addr() IS NULL AND current_setting('listen_addresses')='' AND current_setting('server_version_num')='170012'
 AND (SELECT oid::int8 FROM pg_database WHERE datname=current_database())={oid} AND (SELECT system_identifier::text FROM pg_control_system())='{sid}'
 AND (SELECT count(*) FROM wokker_iiko_admission.account)=1 AND (SELECT count(*) FROM wokker_iiko_admission.attempt)<=1000
 AND a.account='{ac}'::uuid AND a.revision='{rev}'::uuid AND a.credential_fingerprint='{fp}' AND a.active AND NOT a.held AND a.owner_verified AND a.shared_verified AND a.account_seconds=2 AND a.bucket_seconds=600 AND a.lease_seconds=60 AND a.ledger_limit=1000
 AND a.company_key_fingerprint IS NULL AND a.roster_credential_fingerprint IS NULL AND NOT a.company_key_verified
 AND a.lease_until>clock_timestamp() AND t.lane='sales' AND t.state='claimed' AND NOT t.limited_recorded;
ROLLBACK;"""
        raw=self.cmd("exec",policy["central"]["ledger"]["id"],"psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d",DB,"-c",sql,limit=16384)
        lines=raw.splitlines();need(len(lines)==1);claim=decode(lines[0]);lease=datetime.fromisoformat(claim["lease_until"]);need(lease.utcoffset()==timedelta(0));claim["lease_until"]=lease.isoformat();return claim
def persist(journal,claim,sealed):
    d=directory(journal,0,0,0o700);request=p.uid(claim["request"]);f=d/("issued-"+request+".json")
    raw=p.enc(dict(format="WOKKER_PROVIDER_TICKET_ISSUED_V1",claim_sha256=p.sha(claim),sealed=sealed,unknown_until_reconciled=True))
    fd=os.open(f,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o400)
    with os.fdopen(fd,"wb") as w:os.fchmod(w.fileno(),0o400);w.write(raw);w.flush();os.fsync(w.fileno())
    fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def issue(q,req,actual,key,journal,clock=now):
    need(type(req)is dict and req.get("version")==1)
    direct=req.get("operation")=="ISSUE_PROVIDER_TICKET"
    need((direct and set(req)=={"version","operation","request","method","ordinal","nonce"}) or (req.get("operation")=="ISSUE_NEXT_CLAIM_TICKET" and set(req)=={"version","operation","method","ordinal","nonce"}))
    need(type(req["ordinal"])is int and 0<=req["ordinal"]<6 and req["method"]==p.PATHS[req["ordinal"]]);p.pin(req["nonce"])
    if direct:p.uid(req["request"])
    evidence=actual.inspect();claim=actual.claim();need(claim["method"]==req["method"] and (not direct or claim["request"]==req["request"]))
    t=clock();expiry=min(t+timedelta(seconds=4),p.time(claim["lease_until"])-timedelta(milliseconds=1))
    ticket=p.ticket(q["perimeter"],evidence,claim,req["ordinal"],req["nonce"],t,expiry);sealed=p.seal_ticket(ticket,key);persist(journal,claim,sealed)
    return dict(version=1,status="ISSUED",claim=claim,sealed=sealed)
def consume_to_journal(journal,sealed,key,claim,method,t,relay_uid,relay_gid):
    """Relay-side one-use durable marker; persist BEFORE the TLS stream.
    No retry if a marker remains after transport failure.
    """
    seen=set();need(p.consume(sealed,key,seen,t,claim,method));d=directory(journal,relay_uid,relay_gid,0o700)
    request=p.uid(claim["request"]);f=d/("consumed-"+request+".json")
    raw=p.enc(dict(format="WOKKER_PROVIDER_TICKET_CONSUMED_V1",ticket_sha256=p.sha(sealed["ticket"]),claim_sha256=p.sha(claim),nonce=sealed["ticket"]["nonce"],unknown_until_reconciled=True))
    fd=os.open(f,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o400)
    with os.fdopen(fd,"wb") as w:os.fchmod(w.fileno(),0o400);w.write(raw);w.flush();os.fsync(w.fileno())
    fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
    return True
def recv(c):
    b=bytearray()
    while len(b)<=8192:
        x=c.recv(min(4096,8193-len(b)))
        if not x:break
        b.extend(x)
        if b.endswith(b"\n"):break
    need(1<len(b)<=8192 and b.endswith(b"\n") and b.count(b"\n")==1);return decode(bytes(b[:-1]))
def serve(file,pin):
    need(os.geteuid()==0 and sys.flags.isolated and sys.flags.dont_write_bytecode and len(Path("/proc/swaps").read_text().splitlines())==1)
    src=PERIMETER_PATH.lstat();parent=PERIMETER_PATH.parent.lstat();need(stat.S_ISREG(src.st_mode) and src.st_uid==0 and src.st_nlink==1 and not src.st_mode&0o022 and stat.S_ISDIR(parent.st_mode) and parent.st_uid==0 and not parent.st_mode&0o022)
    q=load_config(file,pin);actual=Actual(q);key=read_protected(q["key_file"],0,q["relay_gid"],0o440,32);need(len(key)==32)
    journal=directory(q["journal_dir"],0,0,0o700);directory(SOCK.parent,0,q["relay_gid"],0o710);need(not os.path.lexists(SOCK))
    os.umask(0o077)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(str(SOCK));os.chown(SOCK,0,q["relay_gid"]);os.chmod(SOCK,0o660);listener.listen(2)
        print("CORE_PROVIDER_BROKER_READY_NO_DIRECT_PROVIDER",flush=True)
        while True:
            c,_=listener.accept()
            with c:
                c.settimeout(4)
                try:
                    pid,uid,gid=struct.unpack("3i",c.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));need(pid>0 and (uid,gid)==(q["relay_uid"],q["relay_gid"]))
                    need(load_config(file,pin)==q);response=issue(q,recv(c),actual,key,journal)
                    c.sendall(p.enc(response)+b"\n")
                except Exception:
                    try:c.sendall(b'{"status":"HOLD","version":1}\n')
                    except Exception:pass
if __name__=="__main__":
    if len(sys.argv)==1:print("CORE_PROVIDER_BROKER_OFF_NO_DIRECT_PROVIDER")
    else:
        try:need(len(sys.argv)==4 and sys.argv[1]=="--serve");serve(*sys.argv[2:])
        except BaseException:print("CORE_PROVIDER_BROKER_HOLD_NO_REPLAY",flush=True);raise SystemExit(78) from None
