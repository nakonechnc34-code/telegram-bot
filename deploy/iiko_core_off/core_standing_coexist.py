"""Exact native-portal coexistence fence, no provider and no mutating Docker actions."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import hashlib,json,os,re
def need(x):
    if not x:raise ValueError("HOLD")
def enc(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
def sha(x):return hashlib.sha256(enc(x)).hexdigest()
def pin(x):need(type(x)is str and re.fullmatch("[a-f0-9]{64}",x));return x
def ident(x):return pin(x)
def image(x):need(type(x)is str and re.fullmatch("sha256:[a-f0-9]{64}",x));return x
def utc(x):
    t=datetime.fromisoformat(x);need(t.utcoffset()==timedelta(0));return t
def safe_source(path,vault):
    p=Path(path);v=Path(vault)
    need(p.is_absolute() and p.resolve()==p and v.is_absolute() and v.resolve()==v)
    # No mount containing any core ledger, credential, policy or relay,
    # Docker control, host namespaces or host system tree even by ancestor.
    deny=(Path("/"),Path("/root"),Path("/mnt"),Path("/run"),Path("/var"),Path("/dev"),Path("/dev/shm"),Path("/var/lib"),Path("/var/lib/docker"),Path("/proc"),Path("/sys"),Path("/tmp"),Path("/var/tmp"),Path("/home"),Path("/opt"),Path("/usr"),Path("/etc"),Path("/boot"),Path("/media"),v)
    need(p not in deny and not any(p==x or x in p.parents for x in (Path("/proc"),Path("/sys"),Path("/var/lib/docker"),Path("/run"),Path("/dev")) if x!=Path("/dev") or not p.is_relative_to("/dev/shm")))
    need(not any(re.search(r"iiko|credential|admission|(?:^|[-_])core(?:$|[-_])|egress|docker\.sock",part,re.I) for part in p.parts))
    # Do not expose a parent of any protected namespace. Ordinary portal
    # subdirectories and app DB Unix-socket directory may be independently
    # approved, but not the vault root or any parent.
    need(not v.is_relative_to(p))
    return str(p)
def profile(row,vault,expected_id,expected_image,expected_name):
    need(row["Id"]==ident(expected_id) and row["Image"]==image(expected_image)
         and row["Name"]==expected_name and re.fullmatch("/[A-Za-z0-9_.-]{1,120}",expected_name))
    h=row["HostConfig"];c=row["Config"]
    need(h["NetworkMode"]=="none" and h["ReadonlyRootfs"] is True and h["Privileged"] is False
         and not h.get("PortBindings") and not h.get("PublishAllPorts") and not h.get("CapAdd")
         and {v.upper() for v in h["CapDrop"]}=={"ALL"} and "no-new-privileges:true" in h["SecurityOpt"]
         and h["RestartPolicy"]["Name"] in ("","no") and not h.get("Devices") and not h.get("DeviceRequests")
         and not h.get("DeviceCgroupRules") and h.get("PidMode","") in ("","private")
         and h.get("IpcMode","") in ("","private","none") and h.get("UTSMode","") in ("","private")
         and not h.get("VolumesFrom") and not h.get("Links") and not h.get("ExtraHosts")
         and re.fullmatch("[1-9][0-9]*(?::[1-9][0-9]*)?",c["User"]))
    env=c.get("Env") or []
    names=[]
    for item in env:
        name,sep,value=item.partition("=");need(sep and re.fullmatch("[A-Za-z_][A-Za-z_0-9]*",name))
        need(not re.search(r"IIKO|VENDOR|YANDEX|TELEGRAM|PROXY|SSLKEYLOGFILE|LD_PRELOAD|DOCKER|SSH|S3_|API_KEY|CLIENT_SECRET",name,re.I))
        need(not re.search(r"api-ru\.iiko\.services|iiko-admission|iiko-core|/egress|docker\.sock",value,re.I))
        names.append(name)
    need(len(names)==len(set(names)))
    mounts=[]
    for x in row["Mounts"]:
        t=x["Type"];dst=x["Destination"];need(t in ("bind","tmpfs") and type(x["RW"]) is bool and Path(dst).is_absolute())
        need(not any(re.search(r"iiko|credential|admission|egress|docker\.sock",part,re.I) for part in Path(dst).parts))
        if t=="bind":source=safe_source(x["Source"],vault)
        else:source=x.get("Source","");need(source=="")
        mounts.append(dict(type=t,source=source,destination=dst,rw=x["RW"]))
    mounts.sort(key=lambda x:x["destination"]);need(len({x["destination"] for x in mounts})==len(mounts))
    need(set((row.get("NetworkSettings") or {}).get("Networks") or {})<={"none"})
    stable=dict(id=expected_id,image=expected_image,name=expected_name,config=c,host=h,mounts=mounts)
    return dict(id=expected_id,image=expected_image,name=expected_name,inspect_sha256=sha(stable),mounts_sha256=sha(mounts))
def validate_proof(doc,scope_pin,owner_pin,expiry,t):
    need(set(doc)=={"version","action","checked_at","expires_at","scope_sha256","owner_sha256","containers"}
         and doc["version"]==1 and doc["action"]=="CORE_COEXIST_NATIVE_PORTAL_ONLY"
         and doc["scope_sha256"]==pin(scope_pin) and doc["owner_sha256"]==pin(owner_pin)
         and timedelta(0)<=t-utc(doc["checked_at"])<=timedelta(minutes=10) and utc(doc["expires_at"])==expiry
         and t<expiry<=utc(doc["checked_at"])+timedelta(hours=2))
    arr=doc["containers"];need(type(arr)is list and 1<=len(arr)<=4 and len({x["id"] for x in arr})==len(arr))
    for x in arr:
        need(set(x)=={"id","image","name","inspect_sha256","mounts_sha256"});ident(x["id"]);image(x["image"])
        pin(x["inspect_sha256"]);pin(x["mounts_sha256"]);need(re.fullmatch("/[A-Za-z0-9_.-]{1,120}",x["name"]))
    return {x["id"]:x for x in arr}
class Guard:
    def __init__(self,vault,allowed=None):
        self.vault=vault;self.allowed=allowed or {};self.worker=None
    def __call__(self,docker,extra=(),worker=None):
        raw=docker("ps","-aq","--no-trunc").decode().splitlines();ids=set(raw)
        need(len(ids)==len(raw) and all(ident(x) for x in ids) and set(self.allowed)<=ids)
        new=ids-set(self.allowed)-set(extra)
        need(set(extra)<=ids)
        for cid in extra:
            row,=json.loads(docker("inspect",cid));h=row["HostConfig"]
            need(row["Id"]==cid and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] is True and h["Privileged"] is False and not h.get("PortBindings"))
        if worker is None:need(not new)
        else:
            need(len(new)<=1)
            for x in new:
                row,=json.loads(docker("inspect",x))
                need(row["Id"]==x and row["Name"]==worker[0] and row["Image"]==worker[1] and row["HostConfig"]["NetworkMode"]=="none"
                     and row["HostConfig"]["ReadonlyRootfs"] and not row["HostConfig"]["Privileged"] and not row["HostConfig"]["PortBindings"])
                need(self.worker is None or self.worker==x);self.worker=x
        for cid,expected in self.allowed.items():
            row,=json.loads(docker("inspect",cid))
            need(profile(row,self.vault,cid,expected["image"],expected["name"])==expected)
        return True

def installed(op,r,c,guard):
    m=r.stage_module(c["stage_helper"]);w=op.path(c["work"])
    m.source(op.path(c["bridge"]),False)
    need(op.output("git","-C",w/"source","rev-parse","HEAD").decode().strip()==m.REV
         and not op.output("git","-C",w/"source","status","--porcelain","--untracked-files=no")
         and not (w/"kit/empty.env").read_bytes())
    def docker(*a,**kw):return op.output("docker","--config",w/"cli","--host=unix:///var/run/docker.sock",*a,**kw)
    def eng(*a,**kw):return docker(*a,**kw).decode().strip()
    def stack(*a,**kw):return docker("compose","-p",m.PROJECT,"--env-file",w/"kit/empty.env","-f",w/"kit/compose.json",*a,**kw)
    need(eng("version","--format","{{.Server.Version}}")=="26.1.5+dfsg1"
         and eng("compose","version","--short").removeprefix("v")=="2.26.1-4")
    guard(docker)
    ids=op.decode((w/"kit/images.json").read_bytes())
    m.config_check(w,ids,op.decode((w/"kit/compose.json").read_bytes()),op.decode(stack("--profile","off","config","--format","json")))
    for role,ident in ids.items():need(eng("image","inspect","-f","{{.Id}}",f"{m.PROJECT}/{role}:{m.REV}")==ident)
    data=op.path(Path(c["vault"])/"iiko-admission-off/ledger")
    need(data.stat().st_uid==999 and (data/"PG_VERSION").read_text().strip()=="17"
         and (data/".gate-installed").read_text().strip()=="wokker-iiko-off-v1" and data.stat().st_dev==Path(c["vault"]).stat().st_dev)
    vols={x["Name"]:x for x in op.decode(docker("volume","inspect",m.DATA,m.SOCKET))}
    need(all(v["Driver"]=="local" and v["Scope"]=="local" and v["Labels"]["wokker.iiko.off"]==m.REV for v in vols.values()))
    need(vols[m.DATA]["Options"]=={"type":"none","o":"bind","device":str(data)}
      and vols[m.SOCKET]["Options"]=={"type":"tmpfs","device":"tmpfs","o":"uid=999,gid=999,mode=0755,size=16m,nosuid,nodev,noexec"})
    return m,ids,docker,eng,stack


def setup_gate(rr,c,guard):
    m=rr.stage_module(c["stage_helper"]);w=rr.path(c["work"])
    m.source(rr.path(c["bridge"]),False)
    need(rr.out("git","-C",w/"source","rev-parse","HEAD")==m.REV and
         not rr.out("git","-C",w/"source","status","--porcelain","--untracked-files=no") and not (w/"kit/empty.env").read_bytes())
    def docker(*a):return rr.run("docker","--config",w/"cli","--host=unix:///var/run/docker.sock",*a)
    def eng(*a):return docker(*a).decode().strip()
    def stack(*a):return docker("compose","-p",m.PROJECT,"--env-file",w/"kit/empty.env","-f",w/"kit/compose.json",*a)
    ids=json.loads((w/"kit/images.json").read_bytes())
    m.config_check(w,ids,json.loads((w/"kit/compose.json").read_bytes()),json.loads(stack("--profile","off","config","--format","json")))
    for role,ident in ids.items():need(eng("image","inspect","-f","{{.Id}}",f"{m.PROJECT}/{role}:{m.REV}")==ident)
    cid=stack("ps","-q","ledger").decode().strip()
    need(re.fullmatch("[a-f0-9]{64}",cid));guard(docker,{cid})
    if "ledger_cid" in c:need(c["ledger_cid"]==cid)
    r,=json.loads(docker("inspect",cid));h=r["HostConfig"]
    need(r["Image"]==ids["ledger"] and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] and not h["Privileged"] and not h["PortBindings"]
         and not h["CapAdd"] and {v.upper() for v in h["CapDrop"]}=={"ALL"} and "no-new-privileges:true" in h["SecurityOpt"]
         and h["RestartPolicy"]["Name"] in ("","no") and r["State"]["Running"] is True)
    need({(v["Name"],v["Destination"],v["RW"]) for v in r["Mounts"] if v["Type"]=="volume"}
         =={(m.DATA,"/var/lib/postgresql/data",True),(m.SOCKET,"/var/run/postgresql",True)})
    need(all(v["Type"] in ("volume","tmpfs") for v in r["Mounts"]))
    data=rr.path(str(rr.path(c["vault"])/"iiko-admission-off/ledger"))
    need(eng("exec",cid,"stat","-Lc","%d:%i","/var/lib/postgresql/data")==f"{data.stat().st_dev}:{data.stat().st_ino}"
         and eng("exec",cid,"stat","-fc","%T","/var/run/postgresql")=="tmpfs")
    cpu,period,memory,pids=map(int,eng("exec",cid,"cat","/sys/fs/cgroup/cpu.max","/sys/fs/cgroup/memory.max","/sys/fs/cgroup/pids.max").split())
    need(2*cpu==3*period and memory==1536*2**20 and pids==96)
    return m,ids,cid,docker,stack

def dock(work,*args):
    import subprocess
    w=Path(work);need(w.is_absolute() and w.resolve()==w)
    p=subprocess.run(["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock",*args],
        env={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C"},stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=10)
    need(p.returncode==0);return p.stdout
def actual(vault,work,cid,img,name):
    row,=json.loads(dock(work,"inspect",ident(cid)))
    return profile(row,vault,cid,img,name)
def materialize(output,scope,owner,checked,expires,vault,work,parts):
    need(os.geteuid()==0 and len(parts)%5==0 and 5<=len(parts)<=20)
    entries=[]
    for i in range(0,len(parts),5):
        cid,img,name,config_pin,mount_pin=parts[i:i+5]
        rec=actual(vault,work,cid,img,name)
        need(rec["inspect_sha256"]==pin(config_pin) and rec["mounts_sha256"]==pin(mount_pin))
        entries.append(rec)
    d=dict(version=1,action="CORE_COEXIST_NATIVE_PORTAL_ONLY",checked_at=checked,expires_at=expires,scope_sha256=scope,owner_sha256=owner,containers=entries)
    validate_proof(d,scope,owner,utc(expires),datetime.now(timezone.utc))
    p=Path(output);need(p.parent==Path("/dev/shm") and p.resolve()==p)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as w:w.write(enc(d));w.flush();os.fsync(w.fileno())
    print("CORE_NATIVE_PORTAL_COEXISTENCE_PROOF "+sha(d))
if __name__=="__main__":
    import sys
    os.umask(0o077)
    try:
        if len(sys.argv)==1:print("CORE_NATIVE_PORTAL_COEXISTENCE_OFF")
        elif len(sys.argv)==7 and sys.argv[1]=="--snapshot":
            need(os.geteuid()==0)
            x=actual(*sys.argv[2:]);print("CORE_NATIVE_PORTAL_REVIEW "+x["inspect_sha256"]+" "+x["mounts_sha256"])
        elif len(sys.argv)>=14 and sys.argv[1]=="--materialize":materialize(*sys.argv[2:9],sys.argv[9:])
        else:raise ValueError("HOLD")
    except BaseException:
        print("CORE_NATIVE_PORTAL_COEXISTENCE_HOLD_NO_PROVIDER");raise SystemExit(78) from None
