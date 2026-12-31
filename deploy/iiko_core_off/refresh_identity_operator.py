"""Fast exact refresh of already proven local identity + dedicated gate.
No grant execution, credential storage, or provider call from refresh/review.
Explicit --arm only attaches the previously reviewed one-shot #983 runner.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys
import time
from datetime import datetime, timezone, timedelta

LOCAL_SHA="4c8e0f17896b2aaed045cd4103e8d0d989778d28834281071b743ff4925a309f"
STAGE_SHA="190fcb2f42eabf495742c7e636b2392532684d3e6e8e65ba5f90d37ae5c0f416"
PHRASE="REVIEWED_KNOWN_FENCE_SCOPE_TWO_CALLS"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}

def need(ok):
    if not ok: raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v):need(type(v) is str and re.fullmatch("[a-f0-9]{64}",v));return v
def utc(v):
    d=datetime.fromisoformat(v);need(d.utcoffset()==timedelta(0));return d
def path(v):
    p=Path(v);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def private(p,expected=None):
    p=path(p);fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno());need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and m.st_nlink==1 and
            stat.S_IMODE(m.st_mode) in (0o400,0o600) and 0<m.st_size<32768)
        b=f.read(32768)
    need(expected is None or sha(b)==pin(expected));return b
def public_script(p,expected):
    p=path(p);m=p.stat()
    need(stat.S_ISREG(m.st_mode) and m.st_uid==0 and not m.st_mode&0o022 and sha(p.read_bytes())==expected)
    return p
def write(p,b):
    if not isinstance(b,bytes):b=json.dumps(b,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
    return sha(b)
def run(*a,timeout=60):
    r=sp.run([str(x) for x in a],env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,timeout=timeout)
    need(r.returncode==0);return r.stdout
def out(*a,**kw):return run(*a,**kw).decode().strip()
def stage_module(p):
    p=public_script(p,STAGE_SHA)
    spec=importlib.util.spec_from_file_location("verified_stage984",p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
def fresh_times(cut,provider,owner):
    now=datetime.now(timezone.utc)
    need(all(timedelta(0)<=now-utc(v)<=timedelta(minutes=5) for v in (cut,provider,owner)))
    return now
def setup_gate(c):
    m=stage_module(c["stage_helper"]);w=path(c["work"])
    m.source(path(c["bridge"]),False)
    need(out("git","-C",w/"source","rev-parse","HEAD")==m.REV and
         not out("git","-C",w/"source","status","--porcelain","--untracked-files=no") and not (w/"kit/empty.env").read_bytes())
    def docker(*a):return run("docker","--config",w/"cli","--host=unix:///var/run/docker.sock",*a)
    def eng(*a):return docker(*a).decode().strip()
    def stack(*a):return docker("compose","-p",m.PROJECT,"--env-file",w/"kit/empty.env","-f",w/"kit/compose.json",*a)
    ids=json.loads((w/"kit/images.json").read_bytes())
    m.config_check(w,ids,json.loads((w/"kit/compose.json").read_bytes()),json.loads(stack("--profile","off","config","--format","json")))
    for role,ident in ids.items():need(eng("image","inspect","-f","{{.Id}}",f"{m.PROJECT}/{role}:{m.REV}")==ident)
    cid=stack("ps","-q","ledger").decode().strip()
    need(re.fullmatch("[a-f0-9]{64}",cid) and eng("ps","-aq","--no-trunc")==cid)
    if "ledger_cid" in c:need(c["ledger_cid"]==cid)
    r,=json.loads(docker("inspect",cid));h=r["HostConfig"]
    need(r["Image"]==ids["ledger"] and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] and not h["Privileged"] and not h["PortBindings"]
         and not h["CapAdd"] and {v.upper() for v in h["CapDrop"]}=={"ALL"} and "no-new-privileges:true" in h["SecurityOpt"]
         and h["RestartPolicy"]["Name"] in ("","no") and r["State"]["Running"] is True)
    need({(v["Name"],v["Destination"],v["RW"]) for v in r["Mounts"] if v["Type"]=="volume"}
         =={(m.DATA,"/var/lib/postgresql/data",True),(m.SOCKET,"/var/run/postgresql",True)})
    need(all(v["Type"] in ("volume","tmpfs") for v in r["Mounts"]))
    data=path(str(path(c["vault"])/"iiko-admission-off/ledger"))
    need(eng("exec",cid,"stat","-Lc","%d:%i","/var/lib/postgresql/data")==f"{data.stat().st_dev}:{data.stat().st_ino}"
         and eng("exec",cid,"stat","-fc","%T","/var/run/postgresql")=="tmpfs")
    cpu,period,memory,pids=map(int,eng("exec",cid,"cat","/sys/fs/cgroup/cpu.max","/sys/fs/cgroup/memory.max","/sys/fs/cgroup/pids.max").split())
    need(2*cpu==3*period and memory==1536*2**20 and pids==96)
    return m,ids,cid,docker,stack
def gate_snapshot(c):
    m,ids,cid,docker,stack=setup_gate(c)
    g=stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d","wokker_iiko_qualification","-c",m.SQL)
    s=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
         "--user","10011:10011","--log-driver","none","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
         "--entrypoint","stat",ids["collector"],"-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
    m.gate_values(g,s)
    return cid,g,s
def configure_explicit(a):
    need(len(a)==17)
    cfg,vault,port,oid,system,name,key,proof,old,work,bridge,helper,stage,quiet,fence,legacy,gate_sha=a
    c=dict(vault=str(path(vault)),port=port,oid=oid,system=system,name=name,key=key,proof=str(path(proof)),old=str(path(old)),
       fresh=str(path(old).with_name(path(old).name+"-fresh")),work=str(path(work)),bridge=str(path(bridge)),
       local_helper=str(public_script(helper,LOCAL_SHA)),stage_helper=str(public_script(stage,STAGE_SHA)),
       quiet_since=quiet,fence_until=fence,legacy_sha=legacy,gate_sha=pin(gate_sha))
    need(re.fullmatch("[a-f0-9]{40}",legacy) and utc(quiet)+timedelta(hours=1)<=datetime.now(timezone.utc)<utc(fence))
    oldg=private(path(old)/"gate-state.txt");olds=private(path(old)/"gate-socket.txt")
    cid,g,s=gate_snapshot(c);need(g.strip()==oldg.strip() and s.strip()==olds.strip())
    c.update(ledger_cid=cid,gate_state_sha=sha(g.strip()),gate_socket_sha=sha(s.strip()))
    print("REFRESH_CONFIG_READY_OFF "+write(path(cfg),c),flush=True)
def config(p,expected):
    c=json.loads(private(p,expected));public_script(c["local_helper"],LOCAL_SHA);public_script(c["stage_helper"],STAGE_SHA)
    return c
def refresh(c,cut,cut_sha,provider,provider_sha,owner,owner_sha,phrase):
    need(phrase==PHRASE);now=fresh_times(cut,provider,owner)
    need(now<utc(c["fence_until"]) and utc(c["quiet_since"])+timedelta(hours=1)<=now)
    for x in (cut_sha,provider_sha,owner_sha):pin(x)
    e=path(c["fresh"]);need(not e.exists())
    text=out("/usr/bin/python3","-I","-B",c["local_helper"],"--local",c["vault"],c["port"],c["oid"],c["system"],c["name"],c["key"],c["proof"],e,timeout=90)
    need(text.endswith("LOCAL_EVIDENCE_READY_NO_PROVIDER_NO_GRANT"))
    cid,g,s=gate_snapshot(c)
    need(sha(g.strip())==c["gate_state_sha"] and sha(s.strip())==c["gate_socket_sha"])
    write(e/"gate-state.txt",g);write(e/"gate-socket.txt",s)
    f=dict(legacy_deploy_sha=c["legacy_sha"],replica_actual=0,replica_desired=0,quiet_since=c["quiet_since"],fence_until=c["fence_until"],
      cutover_checked_at=cut,cutover_evidence_sha256=cut_sha,authority_checked_at=owner,authority_evidence_sha256=owner_sha,
      provider_checked_at=provider,provider_evidence_sha256=provider_sha,consent_checked_at=owner,gate_install_evidence_sha256=c["gate_sha"])
    # The explicit operator attestation is only accepted after review of each
    # actual independent fact, owner scope/two-call residual consent, and
    # trusted input. No proof dates are generated or extended here.
    for k in ("all_known_callers_fenced","known_inflight_zero","integration_disconnected","owner_no_known_external_callers",
              "owner_app_and_identity_scope_confirmed","provider_policy_and_origin_verified","gate_install_peer_verified",
              "two_call_residual_risk_accepted","trusted_tty_no_recording","owner_approved_one_shot"):f[k]=True
    fp=write(e/"facts.json",f)
    result=out("/usr/bin/python3","-I","-B",path(c["bridge"])/"compose_local_review.py","--prepare",e,e/"facts.json",fp)
    need(re.fullmatch(r"REVIEW_INPUT_READY_OFF_NO_DB_NO_NETWORK [a-f0-9]{64}",result))
    print("FRESH_CARD_CA_DNS_SAME_GATE_OK_NO_PROVIDER_NO_GRANT",flush=True);print(result,flush=True)
def materialize(c,review_pin):
    e=path(c["fresh"]);b=path(c["bridge"]);stage_module(c["stage_helper"]).source(b,False)
    s=out("/usr/bin/python3","-I","-B",b/"assemble_identity.py","--assemble",c["proof"],e/"reviewed.json",pin(review_pin))
    lines=s.splitlines()
    need(len(lines)==4 and lines[0]=="IDENTITY_MATERIALIZED_OFF_NO_DB_NO_NETWORK" and
         all(re.fullmatch(r"(ARM|ORDER|GRANT)_SHA=[a-f0-9]{64}",x) for x in lines[1:]))
    print(s,flush=True)
def collector(c,mode,arm_pin,egress=None):
    w=path(c["work"]);m,ids,cid,_,_=setup_gate(c)
    args=["docker","--config",str(w/"cli"),"--host=unix:///var/run/docker.sock","run","--rm","-it","--pull","never","--network","none",
        "--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true","--user","10011:10011","--cpus","1",
        "--memory","512m","--memory-swap","512m","--pids-limit","64","--ulimit","core=0:0","--log-driver","none",
        "--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777","--mount",f"type=volume,src={m.SOCKET},dst=/run/postgresql,readonly",
        "--mount",f"type=bind,src={c['proof']},dst=/qualification","--mount",f"type=bind,src={c['bridge']},dst=/bridge,readonly"]
    if egress:args+=["--mount",f"type=bind,src={egress},dst=/egress,readonly"]
    args+=["--entrypoint","python",ids["collector"],"-I","-B","/bridge/private_tls_bridge.py",mode,"/qualification/manifest.json",pin(arm_pin)]
    return sp.run(args,env=ENV).returncode
def arm(c,arm_pin,order_pin):
    # Explicit, owner-controlled one-shot only. No grant creation/reset.
    proof=path(c["proof"]);bridge=path(c["bridge"]);egress=path(c["fresh"]).with_name(path(c["fresh"]).name+"-egress")
    need(sha(private(proof/"relay-order.json"))==pin(order_pin))
    need(not egress.exists());egress.mkdir(mode=0o750);os.chown(egress,0,10011);egress.chmod(0o750)
    log=egress.parent/(egress.name+".log");fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    relay=None
    try:
        with os.fdopen(fd,"wb") as f:
            relay=sp.Popen(["/usr/bin/python3","-I","-B",str(bridge/"private_tls_bridge.py"),"--relay",
                str(proof/"relay-order.json"),pin(order_pin),str(proof),str(egress)],env=ENV,stdin=sp.DEVNULL,stdout=f,stderr=f)
            for _ in range(100):
                if b"PRIVATE_TLS_RELAY_READY" in log.read_bytes():break
                need(relay.poll() is None);time.sleep(.1)
            else:raise ValueError("HOLD")
            need(collector(c,"--armed",arm_pin,egress)==0)
            need(relay.wait(timeout=5)==0 and b"PRIVATE_TLS_RELAY_TWO_STREAMS_CLOSED" in log.read_bytes())
        print("IDENTITY_OPERATOR_TWO_STREAMS_CLOSED",flush=True)
    finally:
        if relay is not None and relay.poll() is None:relay.terminate();relay.wait(timeout=5)
        sock=egress/"https.sock"
        if sock.exists():
            need(stat.S_ISSOCK(sock.lstat().st_mode));sock.unlink()
        egress.rmdir()
def main():
    need(os.geteuid()==0 and sys.flags.isolated and __debug__)
    mode=sys.argv[1]
    if mode=="--configure":configure_explicit(sys.argv[2:]);return
    c=config(sys.argv[2],sys.argv[3])
    if mode=="--refresh" and len(sys.argv)==11:refresh(c,*sys.argv[4:])
    elif mode=="--materialize" and len(sys.argv)==5:materialize(c,sys.argv[4])
    elif mode=="--preflight" and len(sys.argv)==5:need(collector(c,"--preflight",sys.argv[4])==0)
    elif mode=="--arm" and len(sys.argv)==6:arm(c,sys.argv[4],sys.argv[5])
    else:raise ValueError("HOLD")
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("IDENTITY_REFRESH_OFF")
    else:
        try:main()
        except BaseException:
            print("IDENTITY_REFRESH_OR_OPERATOR_HOLD_NO_RETRY",flush=True);raise SystemExit(78) from None
