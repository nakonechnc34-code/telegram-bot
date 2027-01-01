"""Exact six-stream TLS relay with local root ticket broker, OFF.
No change to the original HTTPS validation, 600s bucket or no-retry rule.
"""
import hashlib,importlib.util,json,os,resource,socket,stat,struct,sys,time
from pathlib import Path
from datetime import datetime,timezone,timedelta

BRIDGE_SHA="7edae92ff992834bec93bfcbf70e86fe87f131f2a20742d2ad402a16baf166cd"
BROKER_SHA="76a0933cc60619ee23eab966b055ca531ee6e5bc068364d5f499ae7ee4cd9f6b"
BROKER_SOCKET=Path("/run/wokker-core-provider-broker/permit.sock")
RELAY_UID=65534
UID=10011
POLICY_MAX_BYTES=384*1024  # exact standing policy only
HOST="api-ru.iiko.services"
PATHS=["/api/v2/access_token","/api/inventory/v2/organizations/tree","/api/reporting/v1/olap/columns/get","/api/reporting/v1/olap/get","/api/v2/access_token","/api/reporting/v1/olap/get"]
def need(ok):
    if not ok:raise ValueError("HOLD")
def module(path):
    p=Path(path);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISREG(s.st_mode) and s.st_uid==0
         and not s.st_mode&0o022 and s.st_nlink==1 and hashlib.sha256(p.read_bytes()).hexdigest()==BRIDGE_SHA)
    spec=importlib.util.spec_from_file_location("pinned_bridge",p);b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b);return b
def read_policy(path,pin,owner=UID):
    p=Path(path);need(p.is_absolute() and p.resolve()==p and isinstance(pin,str) and len(pin)==64)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==owner and m.st_nlink==1 and stat.S_IMODE(m.st_mode) in (0o400,0o600) and 0<m.st_size<=POLICY_MAX_BYTES)
        raw=f.read(POLICY_MAX_BYTES+1)
    need(0<len(raw)<=POLICY_MAX_BYTES and hashlib.sha256(raw).hexdigest()==pin)
    def unique(items):
        result=dict(items);need(len(result)==len(items));return result
    return json.loads(raw,object_pairs_hook=unique)
def broker_module():
    f=Path(__file__).absolute().with_name("core_provider_broker_off.py");m=f.lstat()
    need(f.resolve()==f and stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_nlink==1 and not m.st_mode&0o022 and hashlib.sha256(f.read_bytes()).hexdigest()==BROKER_SHA)
    spec=importlib.util.spec_from_file_location("verified_ticket_broker",f);b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b);return b
def rpc(b,sock,doc):
    p=Path(sock);m=p.lstat();need(p==BROKER_SOCKET and p.resolve()==p and stat.S_ISSOCK(m.st_mode) and m.st_uid==0 and m.st_gid==RELAY_UID and stat.S_IMODE(m.st_mode)==0o660)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
        s.settimeout(3);s.connect(str(p));pid,uid,gid=struct.unpack("3i",s.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12));need(pid>0 and uid==gid==0)
        s.sendall(b.p.enc(doc)+b"\n");raw=bytearray()
        while len(raw)<=16384:
            chunk=s.recv(min(4096,16385-len(raw)))
            if not chunk:break
            raw.extend(chunk)
            if raw.endswith(b"\n"):break
        need(1<len(raw)<=16384 and raw.endswith(b"\n") and raw.count(b"\n")==1)
        return b.decode(bytes(raw[:-1]))
def authorize_stream(b,sock,policy,policy_pin,perimeter_pin,key,journal,ordinal,relay_uid=RELAY_UID,relay_gid=RELAY_UID,request_rpc=rpc,clock=lambda:datetime.now(timezone.utc)):
    need(type(ordinal)is int and 0<=ordinal<6);nonce=os.urandom(32).hex();method=PATHS[ordinal]
    response=request_rpc(b,sock,dict(version=1,operation="ISSUE_NEXT_CLAIM_TICKET",method=method,ordinal=ordinal,nonce=nonce))
    need(type(response)is dict and set(response)=={"version","status","claim","sealed"} and response["version"]==1 and response["status"]=="ISSUED")
    claim=response["claim"];sealed=response["sealed"];t=sealed["ticket"]
    need(claim["account"]==policy["account"] and claim["revision"]==policy["revision"] and claim["standing_policy_sha256"]==policy_pin and claim["method"]==method
      and t["perimeter_sha256"]==perimeter_pin and t["standing_policy_sha256"]==policy_pin and t["ordinal"]==ordinal and t["nonce"]==nonce)
    return b.consume_to_journal(journal,sealed,key,claim,method,clock(),relay_uid,relay_gid)
class Window:
    def __init__(self,max_generations,expiry):
        need(type(max_generations)is int and 1<=max_generations<=166)
        self.max_generations=max_generations;self.expiry=expiry;self.batch=0;self.total=0;self.start=None;self.last_olap=None;self.refresh=None
    def allowed(self,t):
        need(t<self.expiry and self.total<6*self.max_generations)
        ordinal=self.total%6
        if ordinal==0:
            if self.total:need(self.last_olap is not None and t>=self.last_olap+600)
            self.batch+=1;self.start=t;self.refresh=None
        elif ordinal<4:need(t<self.start+70)
        elif ordinal==4:
            need(self.last_olap is not None and t>=self.last_olap+600);self.refresh=t
        else:need(self.refresh is not None and self.refresh<=t<self.refresh+40 and t>=self.last_olap+600)
        if ordinal in (3,5):self.last_olap=t
        self.total+=1
        return min(self.expiry,t+16,self.start+70) if ordinal<4 else min(self.expiry,t+16,self.refresh+40)
def serve(bridge_script,policy,pin,egress,broker_socket,broker_key,consume_journal,perimeter_pin):
    need(os.geteuid()==0 and len(Path("/proc/swaps").read_text().splitlines())==1 and not os.getenv("SSLKEYLOGFILE"))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    b=module(bridge_script);d=read_policy(policy,pin,UID);broker=broker_module();broker.p.pin(perimeter_pin);need(Path(broker_socket)==BROKER_SOCKET)
    broker.directory(consume_journal,RELAY_UID,RELAY_UID,0o700)
    need(d["version"]==1 and d["mode"]=="CORE_COMBINED_METRICS_PERSISTENT_ACK_READ_ONLY"
         and d["exact_paths"]==PATHS and d["limits"]==[2,600,60,1000] and d["max_calls_per_generation"]==6 and d["exact_stages"]==["AUTH","TREE","METADATA","PAYMENT_NET_CHECKS","AUTH_REFRESH","INDEPENDENT_HOUR_NET_CHECKS_DISCOUNT"]
         and all(d[k] is True for k in ("owner_standing_read_only_approved","all_known_other_callers_fenced","unknown_external_callers_accepted",
            "roster_frozen","no_retry","no_publication","no_stoplists","no_extra_history")))
    checked=datetime.fromisoformat(d["checked_at"]);now=datetime.now(timezone.utc);authority=d["standing_authority"];end=authority["active_until"];expiry=datetime.fromisoformat(end) if end is not None else datetime.max.replace(tzinfo=timezone.utc)
    need(checked.utcoffset()==expiry.utcoffset()==timedelta(0) and checked<=now<expiry and authority["revoked"] is False and 1<=d["max_generations"]<=(1000-d["initial_count"])//6)
    ip=b.safe_ip(d["provider_ipv4"]);need(ip in {x[4][0] for x in socket.getaddrinfo(HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
    root=Path(egress);s=root.lstat();need(root.parent==Path("/dev/shm") and root.resolve()==root and
       stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==UID and stat.S_IMODE(s.st_mode)==0o750 and not any(root.iterdir()))
    clock_end=float("inf") if end is None else time.monotonic()+(expiry-now).total_seconds();w=Window(d["max_generations"],clock_end)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        path=root/"https.sock";listener.bind(str(path));os.chown(path,0,UID);os.chmod(path,0o660);listener.listen(1)
        os.setgroups([]);os.setgid(RELAY_UID);os.setuid(RELAY_UID);need(os.geteuid()==RELAY_UID)
        key=broker.read_protected(broker_key,0,RELAY_UID,0o440,32);need(len(key)==32)
        print("CORE_COMBINED_REFRESH_PRIVATE_RELAY_READY",flush=True)
        while time.monotonic()<clock_end and w.total<6*w.max_generations:
            listener.settimeout(max(.001,min(30,clock_end-time.monotonic())))
            try:client,_=listener.accept()
            except TimeoutError:continue
            with client:
                t=time.monotonic();need(b.peer_uid(client)==UID)
                ordinal=w.total%6;was=w.batch;end=w.allowed(t)
                if w.batch!=was:
                    # No automatic IP substitution or alternate endpoint.
                    need(ip in {x[4][0] for x in socket.getaddrinfo(HOST,443,socket.AF_INET,socket.SOCK_STREAM)})
                need(authorize_stream(broker,broker_socket,d,pin,perimeter_pin,key,consume_journal,ordinal) and time.monotonic()<end)
                with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as remote:
                    remote.settimeout(end-time.monotonic());remote.connect((ip,443));b.raw_stream(client,remote,end)
                print("CORE_COMBINED_REFRESH_PRIVATE_STREAM_COMPLETE "+str(w.total),flush=True)
        print("CORE_COMBINED_REFRESH_PRIVATE_RELAY_STOPPED",flush=True)
if __name__=="__main__":
    if len(sys.argv)==1:print("CORE_COMBINED_REFRESH_RELAY_OFF_NO_PROVIDER_NO_DATABASE")
    else:
        try:
            need(len(sys.argv)==10 and sys.argv[1]=="--serve")
            serve(*sys.argv[2:])
        except BaseException:
            print("CORE_COMBINED_REFRESH_RELAY_HOLD_NO_RETRY",flush=True);raise SystemExit(78) from None
