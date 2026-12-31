"""Prepare pinned identity operator source and attest existing dedicated ledger.
No provider requests, owner input, grants, production DB access, or publication.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import sys

REV="98bbe136e4107a429cd9cd320f2fbf619b2acd04"
REV983="b836bfe305b89baf6e08293bf0439aaa548e0441"
REVIEW="1374a8a9d8d4d9e8bc22dbc70bc61141f0faf4fb"
PROJECT="wokker-iiko-off"
DATA=PROJECT+"-ledger17";SOCKET=PROJECT+"-socket"
PINS={
 "private_tls_bridge.py":(REV983,"7edae92ff992834bec93bfcbf70e86fe87f131f2a20742d2ad402a16baf166cd"),
 "identity_only.py":(REV983,"e403898d62a3078818e08c9054287fca433c5c937e474b47820683cde66ef62d"),
 "assemble_identity.py":(REV983,"173e7211078cd801bfae32d9101403bed784a190fc80b306a8ae6d6a60842f19"),
 "compose_local_review.py":(REVIEW,"4faff4f34c5dfa2696e4a93855874d68cf9a9d46bdc70cbdb6dcfae7a316b1c5")}
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
SQL="""SELECT current_setting('server_version_num'),inet_server_addr() IS NULL,
current_setting('listen_addresses')='',(SELECT oid::int8 FROM pg_database WHERE datname=current_database()),
(SELECT count(*) FROM wokker_iiko_admission.account),(SELECT count(*) FROM wokker_iiko_admission.method),
(SELECT count(*) FROM wokker_iiko_admission.attempt),(SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL
 OR type <> 'local' OR auth_method NOT IN ('peer','reject'))"""
def need(ok):
    if not ok: raise ValueError("HOLD")
def path(v):
    p=Path(v);need(p.is_absolute() and p.resolve()==p and p!=Path("/"));return p
def run(*a,timeout=60):
    r=sp.run([str(x) for x in a],env=ENV,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.PIPE,timeout=timeout)
    need(r.returncode==0);return r.stdout
def out(*a,**kw):return run(*a,**kw).decode().strip()
def sha(raw):return hashlib.sha256(raw).hexdigest()
def write(p,raw,mode=0o600):
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as w:os.fchmod(w.fileno(),mode);w.write(raw);w.flush();os.fsync(w.fileno())
def source(directory,download):
    if not directory.exists():
        need(download);directory.mkdir(mode=0o755);directory.chmod(0o755)
    need(directory.resolve()==directory and directory.stat().st_uid==0 and stat.S_IMODE(directory.stat().st_mode)==0o755)
    need({p.name for p in directory.iterdir()}<=set(PINS))
    for f,(ref,pin) in PINS.items():
        dest=directory/f
        if not dest.exists():
            need(download)
            raw=run("curl","-fsS","--max-time","40",f"https://raw.githubusercontent.com/nakonechnc34-code/telegram-bot/{ref}/deploy/iiko_core_off/{f}")
            need(sha(raw)==pin);write(dest,raw,0o444)
        need(dest.resolve()==dest and dest.stat().st_uid==0 and stat.S_IMODE(dest.stat().st_mode)==0o444 and sha(dest.read_bytes())==pin)
    print("IDENTITY_OPERATOR_FOUR_SOURCES_PINNED_OFF",flush=True)
def config_check(work,ids,doc,effective):
    expected=json.loads((work/"source/deploy/iiko_core_off/compose.template.json").read_bytes())
    for role in ("ledger","collector"):
        tag=f"{PROJECT}/{role}:{REV}";expected["services"][role]["image"]=tag
        svc=effective["services"][role]
        need(svc["image"]==tag and svc["pull_policy"]=="never" and svc["network_mode"]=="none"
             and svc["read_only"] is True and not any(svc.get(k) for k in ("ports","build","privileged","devices","cap_add","environment")))
    need(doc==expected and set(ids)=={"ledger","collector"} and all(re.fullmatch(r"sha256:[a-f0-9]{64}",v) for v in ids.values()))
    need({v["name"] for v in effective["volumes"].values()}=={DATA,SOCKET})
def gate_values(g,s):
    a=g.decode().strip().split("|");b=s.decode().strip().split("|")
    need(len(a)==8 and a[:3]==["170012","t","t"] and a[4:]==["0","0","0","0"]
         and a[3].isdigit() and int(a[3])>0)
    need(len(b)==3 and b[2]=="999" and all(x.isdigit() and int(x)>0 for x in b))
def main():
    phase="ARGUMENTS";started=False;cid=None
    try:
        need(os.geteuid()==0 and sys.flags.isolated and __debug__ and len(sys.argv)==6 and sys.argv[1]=="--stage")
        vault,work,evidence,bridge=map(path,sys.argv[2:])
        need(evidence.parent==Path("/dev/shm") and evidence.stat().st_uid==0 and stat.S_IMODE(evidence.stat().st_mode)==0o700
             and not (evidence/"gate-state.txt").exists() and not (evidence/"gate-socket.txt").exists())
        need(len(Path("/proc/swaps").read_text().splitlines())==1 and
             any(l.split()[1:3]==["/dev/shm","tmpfs"] for l in Path("/proc/mounts").read_text().splitlines()))
        phase="PINNED_SOURCES";source(bridge,True)
        phase="INSTALLED_IDENTITY"
        need(out("git","-C",work/"source","rev-parse","HEAD")==REV
             and not out("git","-C",work/"source","status","--porcelain","--untracked-files=no")
             and not (work/"kit/empty.env").read_bytes())
        def docker(*a,**kw):return run("docker","--config",work/"cli","--host=unix:///var/run/docker.sock",*a,**kw)
        def eng(*a,**kw):return docker(*a,**kw).decode().strip()
        def stack(*a,**kw):return docker("compose","-p",PROJECT,"--env-file",work/"kit/empty.env","-f",work/"kit/compose.json",*a,**kw)
        need(eng("version","--format","{{.Server.Version}}")=="26.1.5+dfsg1"
             and eng("compose","version","--short").removeprefix("v")=="2.26.1-4" and not eng("ps","-aq"))
        ids=json.loads((work/"kit/images.json").read_bytes());doc=json.loads((work/"kit/compose.json").read_bytes())
        effective=json.loads(stack("--profile","off","config","--format","json"))
        config_check(work,ids,doc,effective)
        for role,ident in ids.items():
            row,=json.loads(docker("image","inspect",f"{PROJECT}/{role}:{REV}"))
            need(row["Id"]==ident and row["Config"]["Labels"]["wokker.iiko.off"]==REV)
        data=vault/"iiko-admission-off/ledger";need(data.resolve()==data and data.is_dir() and data.stat().st_uid==999
            and (data/"PG_VERSION").read_text().strip()=="17" and (data/".gate-installed").read_text().strip()=="wokker-iiko-off-v1")
        need(out("findmnt","-rn","--target",vault,"-o","TARGET")==str(vault) and
             out("findmnt","-rn","--target",vault,"-o","FSTYPE")=="ext4" and data.stat().st_dev==vault.stat().st_dev)
        src=Path(out("findmnt","-rn","--target",vault,"-o","SOURCE"))
        need(stat.S_ISBLK(src.stat().st_mode) and out("lsblk","-dnro","TYPE",src)=="crypt" and
             len(re.findall(r"(?m)^\s*type:\s+LUKS2\s*$",out("cryptsetup","status",src)))==1)
        vols={x["Name"]:x for x in json.loads(docker("volume","inspect",DATA,SOCKET))}
        need(all(v["Driver"]=="local" and v["Scope"]=="local" and v["Labels"]["wokker.iiko.off"]==REV for v in vols.values()))
        need(vols[DATA]["Options"]=={"type":"none","o":"bind","device":str(data)}
             and vols[SOCKET]["Options"]=={"type":"tmpfs","device":"tmpfs","o":"uid=999,gid=999,mode=0755,size=16m,nosuid,nodev,noexec"})
        phase="DEDICATED_GATE"
        started=True
        stack("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
        cid=stack("ps","-q","ledger").decode().strip()
        need(re.fullmatch("[a-f0-9]{64}",cid) and eng("ps","-aq","--no-trunc")==cid)
        r,=json.loads(docker("inspect",cid));h=r["HostConfig"]
        need(r["Image"]==ids["ledger"] and h["NetworkMode"]=="none" and h["ReadonlyRootfs"] and not h["Privileged"] and not h["PortBindings"] and
             not h["CapAdd"] and {v.upper() for v in h["CapDrop"]}=={"ALL"} and "no-new-privileges:true" in h["SecurityOpt"] and h["RestartPolicy"]["Name"] in ("","no"))
        need({(m["Name"],m["Destination"],m["RW"]) for m in r["Mounts"] if m["Type"]=="volume"}
             =={(DATA,"/var/lib/postgresql/data",True),(SOCKET,"/var/run/postgresql",True)})
        need(all(m["Type"] in ("volume","tmpfs") for m in r["Mounts"]))
        cpu,period,memory,pids=map(int,eng("exec",cid,"cat","/sys/fs/cgroup/cpu.max","/sys/fs/cgroup/memory.max","/sys/fs/cgroup/pids.max").split())
        need(2*cpu==3*period and memory==1536*2**20 and pids==96)
        need(eng("exec",cid,"stat","-Lc","%d:%i","/var/lib/postgresql/data")==f"{data.stat().st_dev}:{data.stat().st_ino}")
        need(eng("exec",cid,"stat","-fc","%T","/var/run/postgresql")=="tmpfs")
        g=stack("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1","-h","/var/run/postgresql","-d","wokker_iiko_qualification","-c",SQL)
        s=docker("run","--rm","--pull","never","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true",
                 "--user","10011:10011","--mount",f"type=volume,src={SOCKET},dst=/run/postgresql,readonly","--entrypoint","stat",ids["collector"],
                 "-Lc","%d|%i|%u","/run/postgresql/.s.PGSQL.5432")
        gate_values(g,s)
        write(evidence/"gate-state.txt",g);write(evidence/"gate-socket.txt",s)
        print("DEDICATED_GATE_FRESH_EMPTY_UNIX_PEER_EVIDENCE_OK",flush=True)
        print("GATE_ONLY_RUNNING_NO_GRANT_NO_PROVIDER",flush=True)
        return 0
    except BaseException:
        if started:
            try:
                cid=cid or stack("ps","-q","ledger").decode().strip()
                if re.fullmatch("[a-f0-9]{64}",cid):
                    r,=json.loads(docker("inspect",cid))
                    if r["Image"]==ids["ledger"] and r["Config"]["Labels"]["com.docker.compose.project"]==PROJECT:
                        eng("stop","--time","30",cid)
            except BaseException:pass
        print("IDENTITY_STAGE_HOLD_"+phase,flush=True)
        return 78
if __name__=="__main__":
    os.umask(0o077)
    if len(sys.argv)==1:print("IDENTITY_OPERATOR_STAGE_OFF")
    elif len(sys.argv)==6 and sys.argv[1]=="--review":
        try:
            need(os.geteuid()==0 and sys.flags.isolated and __debug__)
            bridge,evidence,facts=map(path,sys.argv[2:5])
            source(bridge,False)
            result=out("/usr/bin/python3","-I","-B",bridge/"compose_local_review.py","--prepare",evidence,facts,sys.argv[5])
            need(re.fullmatch(r"REVIEW_INPUT_READY_OFF_NO_DB_NO_NETWORK [a-f0-9]{64}",result))
            print(result,flush=True)
        except BaseException:
            print("IDENTITY_REVIEW_HOLD_NO_GRANT",flush=True);raise SystemExit(78) from None
    else:raise SystemExit(main())
