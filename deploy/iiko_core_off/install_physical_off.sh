#!/bin/bash
# OFF-only physical installer. Independently check this file's SHA256 before use.
set -eu
umask 077
exec /usr/bin/python3 -I - "$@" <<'PY'
import json, os, re, stat, subprocess as sp, sys, tempfile
from pathlib import Path

REV="98bbe136e4107a429cd9cd320f2fbf619b2acd04"
PINS=("34fbc7526b108935cc09d01b1781672e1ff94bc3","d08cdd764af097badd9908e3006499d9527893ca",
      "e919b11975d5d0a14e2d9f26c08bc4ac566765cb","f4696942071ce9f24d0c84f086fe066fb341f8c9")
PROJECT="wokker-iiko-off"
DATA=PROJECT+"-ledger17"
SOCKET=PROJECT+"-socket"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
phase="ARGUMENTS"
started=False
ledger_id=None
log=None
images={}
work=None

def need(ok):
    if not ok:
        raise ValueError("HOLD")
def cmd(*args,timeout=60,ok=(0,),cwd=None):
    p=sp.run([str(x) for x in args],env=ENV,cwd=cwd,stdin=sp.DEVNULL,
             stdout=sp.PIPE,stderr=sp.PIPE,timeout=timeout)
    if log is not None and (p.returncode not in ok or timeout>60):
        with log.open("ab") as file:
            file.write(p.stdout+p.stderr)
    need(p.returncode in ok)
    return p.stdout.decode().strip(),p.returncode
def run(*args,**kw):
    return cmd(*args,**kw)[0]
def docker(*args,**kw):
    return cmd("docker","--config",cfg,"--host=unix:///var/run/docker.sock",*args,**kw)
def eng(*args,**kw):
    return docker(*args,**kw)[0]
def stack(*args,**kw):
    return docker("compose","-p",PROJECT,"--env-file",work/"kit/empty.env",
                  "-f",work/"kit/compose.json",*args,**kw)
def st(*args,**kw):
    return stack(*args,**kw)[0]
def git(*args):
    return run("git","-c","core.hooksPath=/dev/null","-C",work/"source",*args,timeout=180)
def identity(path):
    s=path.stat()
    return s.st_dev,s.st_ino
def space(path):
    s=os.statvfs(path)
    return s.f_bavail*s.f_frsize
def canonical(value,exists=True):
    need(re.fullmatch(r"/[A-Za-z0-9._/-]+",value) is not None)
    p=Path(value)
    need(str(p)==value and p!=Path("/") and p.resolve(strict=exists)==p)
    return p
def vault_guard(vault):
    need(run("findmnt","-rn","--target",vault,"-o","TARGET")==str(vault))
    need(run("findmnt","-rn","--target",vault,"-o","FSTYPE")=="ext4")
    src=Path(run("findmnt","-rn","--target",vault,"-o","SOURCE"))
    need(stat.S_ISBLK(src.stat().st_mode) and run("lsblk","-dnro","TYPE",src)=="crypt")
    need(len(re.findall(r"(?m)^\s*type:\s+LUKS2\s*$",run("cryptsetup","status",src)))==1)
    need("rw" in run("findmnt","-rn","--target",vault,"-o","OPTIONS").split(","))
    # Guard only. Never traverse the restored PGDATA or connect to its socket.
    protected=vault/"pgdata"
    need(protected.is_dir() and not protected.is_symlink() and protected.resolve()==protected)
    return vault.stat().st_dev,identity(protected)
def collision_free():
    need(not eng("ps","-aq") and not eng("volume","ls","-q","--filter","name=wokker-iiko-off-"))
def check_images():
    for role,ident in images.items():
        need(eng("image","inspect","-f","{{.Id}}",f"{PROJECT}/{role}:{REV}")==ident)
def check_config():
    kit=work/"kit"
    expected=json.loads((work/"source/deploy/iiko_core_off/compose.template.json").read_bytes())
    doc=json.loads((kit/"compose.json").read_bytes())
    effective=json.loads(st("--profile","off","config","--format","json"))
    for role in ("ledger","collector"):
        tag=f"{PROJECT}/{role}:{REV}"
        expected["services"][role]["image"]=tag
        svc=effective["services"][role]
        need(svc["image"]==tag and svc["pull_policy"]=="never" and svc["network_mode"]=="none"
             and svc["read_only"] is True and not any(svc.get(k) for k in
                ("ports","build","privileged","devices","cap_add","environment")))
    need(doc==expected and not (kit/"empty.env").read_bytes())
    need({v["name"] for v in effective["volumes"].values()}=={DATA,SOCKET})
def check_volumes(ledger):
    rows=json.loads(eng("volume","inspect",DATA,SOCKET))
    a,b=[next(x for x in rows if x["Name"]==name) for name in (DATA,SOCKET)]
    need(all(x["Driver"]=="local" and x["Scope"]=="local" and x["Labels"]["wokker.iiko.off"]==REV for x in (a,b)))
    need(a["Options"]=={"type":"none","o":"bind","device":str(ledger)})
    need(b["Options"]=={"type":"tmpfs","device":"tmpfs","o":"uid=999,gid=999,mode=0755,size=16m,nosuid,nodev,noexec"})
def check_container(cid,role):
    row,=json.loads(eng("inspect",cid)); h=row["HostConfig"]
    pg=role=="ledger"
    uid,cpu,mem,pids=(999,1.5,1536,96) if pg else (10011,1,512,64)
    need(row["Image"]==images[role] and row["Config"]["User"]==f"{uid}:{uid}"
         and h["ReadonlyRootfs"] and not h["Privileged"] and not h["CapAdd"]
         and {v.upper() for v in h["CapDrop"]}=={"ALL"}
         and "no-new-privileges:true" in h["SecurityOpt"] and h["NetworkMode"]=="none"
         and not h["PortBindings"] and not h["PublishAllPorts"] and not h["Devices"]
         and h["RestartPolicy"]["Name"] in ("","no"))
    vols={(m["Name"],m["Destination"],m["RW"]) for m in row["Mounts"] if m["Type"]=="volume"}
    expected={(DATA,"/var/lib/postgresql/data",True),(SOCKET,"/var/run/postgresql",True)} if pg else {
        (SOCKET,"/run/postgresql",False)}
    need(vols==expected and all(m["Type"] in ("volume","tmpfs") for m in row["Mounts"])
         and h["Memory"]==h["MemorySwap"]==mem*2**20 and h["PidsLimit"]==pids and h["NanoCpus"]==cpu*10**9)
def actual_limits(lines,cpu,mem,pids):
    need(len(lines)==3)
    q,p=map(int,lines[0].split())
    need(q==cpu*p and int(lines[1])==mem*2**20 and int(lines[2])==pids)
def sql(statement):
    return st("exec","-T","ledger","psql","-XAtq","-v","ON_ERROR_STOP=1",
              "-h","/var/run/postgresql","-d","wokker_iiko_qualification","-c",statement)
def proof():
    need(sql("""SELECT current_setting('server_version_num'),inet_server_addr() IS NULL,
        current_setting('listen_addresses')='',current_setting('fsync'),current_setting('synchronous_commit'),
        current_setting('data_checksums'),(SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL
        OR type <> 'local' OR auth_method NOT IN ('peer','reject')),
        (SELECT count(*) FROM wokker_iiko_admission.account),
        (SELECT count(*) FROM wokker_iiko_admission.method),
        (SELECT count(*) FROM wokker_iiko_admission.attempt)""")=="170012|t|t|on|on|on|0|0|0|0")

def main():
    global phase,work,cfg,log,started,ledger_id,images
    need(os.geteuid()==0 and len(sys.argv)==4 and sys.argv[1]=="--install-off")
    vault=canonical(sys.argv[2])
    work=canonical(sys.argv[3],False)
    need(not work.exists() and not work.is_symlink() and vault not in work.parents and work not in vault.parents)
    parent=work.parent
    need(parent.is_dir() and parent.stat().st_uid==0 and not parent.stat().st_mode&0o022)
    new_root=vault/"iiko-admission-off"; ledger=new_root/"ledger"
    need(not new_root.exists() and not new_root.is_symlink())
    phase="HOST_PREFLIGHT"
    vault_id,protected_id=vault_guard(vault)
    need(run("stat","-fc","%T","/sys/fs/cgroup")=="cgroup2fs"
         and len(Path("/proc/swaps").read_text().splitlines())==1 and int(run("nproc"))>=4)
    mem={l.split(":")[0]:int(l.split()[1]) for l in Path("/proc/meminfo").read_text().splitlines()
         if l.startswith(("MemTotal:","MemAvailable:"))}
    need(mem["MemTotal"]>=7600000 and mem["MemAvailable"]>=4194304
         and space(vault)>=4*2**30 and space(parent)>=8*2**30)
    need(stat.S_ISSOCK(Path("/var/run/docker.sock").stat().st_mode))
    with tempfile.TemporaryDirectory(prefix="iiko-off-preflight-") as temp:
        cfg=Path(temp)
        need(eng("version","--format","{{.Server.Version}}")=="26.1.5+dfsg1"
             and eng("compose","version","--short").removeprefix("v")=="2.26.1-4"
             and eng("info","--format","{{.CgroupVersion}}")=="2")
        collision_free()
        root=Path(eng("info","--format","{{.DockerRootDir}}")).resolve()
        need(root!=vault and vault not in root.parents and space(root)>=8*2**30)
        for role in ("ledger","collector"):
            need(not eng("image","ls","-q",f"{PROJECT}/{role}:{REV}"))
    print("OFF_HOST_PREFLIGHT_OK 4CPU_8GB_CLASS NO_SWAP CGROUP_V2",flush=True)
    phase="SOURCE"
    work.mkdir(mode=0o700)
    cfg=work/"cli"; cfg.mkdir(mode=0o700); (work/"source").mkdir(mode=0o700)
    log=work/"operator.log"; log.touch(mode=0o600)
    git("init","-q")
    git("remote","add","origin","https://github.com/nakonechnc34-code/telegram-bot.git")
    git("fetch","--no-tags","--depth=1","origin",REV,*PINS)
    git("checkout","--detach",REV)
    need(git("rev-parse","HEAD")==REV and not git("status","--porcelain","--untracked-files=no")
         and all(git("cat-file","-t",p)=="commit" for p in PINS))
    phase="BUILD"
    run("python3","-I","deploy/iiko_core_off/kit.py","--inputs",REV,work/"inputs",cwd=work/"source",timeout=600)
    run("python3","-I","deploy/iiko_core_off/kit.py","--build",REV,work/"inputs",work/"kit",cwd=work/"source",timeout=600)
    images=json.loads((work/"kit/images.json").read_bytes())
    need(set(images)=={"ledger","collector"} and all(re.fullmatch(r"sha256:[a-f0-9]{64}",v) for v in images.values()))
    check_images(); check_config(); collision_free()
    print("OFF_EXACT_SOURCE_AND_IMAGES_OK",flush=True)
    phase="VOLUMES"
    need(vault_guard(vault)==(vault_id,protected_id) and not new_root.exists() and not new_root.is_symlink())
    need(space(vault)>=4*2**30)
    new_root.mkdir(mode=0o700); ledger.mkdir(mode=0o700); os.chown(ledger,999,999)
    s=ledger.stat()
    need(s.st_dev==vault_id and s.st_uid==s.st_gid==999 and stat.S_IMODE(s.st_mode)==0o700 and not any(ledger.iterdir()))
    eng("volume","create","--driver","local","--label",f"wokker.iiko.off={REV}",
        "--opt","type=none","--opt","o=bind","--opt",f"device={ledger}",DATA)
    eng("volume","create","--driver","local","--label",f"wokker.iiko.off={REV}",
        "--opt","type=tmpfs","--opt","device=tmpfs","--opt","o=uid=999,gid=999,mode=0755,size=16m,nosuid,nodev,noexec",SOCKET)
    check_volumes(ledger)
    print("OFF_ENCRYPTED_LEDGER_AND_TMPFS_SOCKET_OK",flush=True)
    phase="INSTALL"
    check_images()
    st("run","--rm","-T","--no-deps","ledger","install-off",timeout=120)
    need((ledger/"PG_VERSION").read_text().strip()=="17" and
         (ledger/".gate-installed").read_text().strip()=="wokker-iiko-off-v1")
    phase="LEDGER"
    check_images(); started=True
    st("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
    ledger_id=st("ps","-q","ledger")
    need(re.fullmatch(r"[a-f0-9]{64}",ledger_id) and eng("ps","-q","--no-trunc")==ledger_id)
    check_container(ledger_id,"ledger")
    actual_limits(eng("exec",ledger_id,"cat","/sys/fs/cgroup/cpu.max","/sys/fs/cgroup/memory.max","/sys/fs/cgroup/pids.max").splitlines(),1.5,1536,96)
    need(eng("exec",ledger_id,"stat","-fc","%T","/var/run/postgresql")=="tmpfs")
    need(eng("exec",ledger_id,"stat","-Lc","%d:%i","/var/lib/postgresql/data")==f"{identity(ledger)[0]}:{identity(ledger)[1]}")
    proof()
    print("OFF_LEDGER_PG17_UNIX_ONLY_ZERO_GRANTS_ZERO_ATTEMPTS LIMITS_1.5CPU_1536MiB_96PID",flush=True)
    phase="COLLECTOR"
    check_images()
    need(st("run","--rm","-T","--no-deps","collector")=="COLLECTOR_QUALIFICATION_OFF_NO_PROVIDER_NO_DATABASE")
    need(stack("run","--rm","-T","--no-deps","collector","--armed",ok=(78,))[1]==78)
    # Same fixed profile, no ingress or database operation: print only cgroup
    # numbers and execute exact OFF entrypoint. Retain created container just
    # long enough to inspect confinement, then remove only its verified ID.
    name=PROJECT+"-collector-check"
    diag=st("run","-T","--no-deps","--name",name,"--entrypoint","/bin/sh","collector","-ec",
        "cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max /sys/fs/cgroup/pids.max; exec python -I -B off.py").splitlines()
    need(len(diag)==4 and diag[3]=="COLLECTOR_QUALIFICATION_OFF_NO_PROVIDER_NO_DATABASE")
    actual_limits(diag[:3],1,512,64)
    cid=eng("inspect","-f","{{.Id}}",name)
    check_container(cid,"collector")
    need(eng("inspect","-f","{{.State.ExitCode}}",cid)=="0")
    eng("rm",cid)
    proof()
    print("OFF_COLLECTOR_NO_PROVIDER_NO_DATABASE ARMED_REJECTED LIMITS_1CPU_512MiB_64PID",flush=True)
    phase="STOP_RESTART"
    before=sql("SELECT system_identifier FROM pg_control_system()")
    need(re.fullmatch("[0-9]+",before) is not None)
    st("stop","--timeout","30","ledger")
    need(eng("inspect","-f","{{.State.ExitCode}}",ledger_id)=="0" and not eng("ps","-q"))
    check_images()
    st("up","-d","--wait","--wait-timeout","60","--no-build","--pull","never",timeout=100)
    need(st("ps","-q","ledger")==ledger_id and sql("SELECT system_identifier FROM pg_control_system()")==before)
    proof()
    st("stop","--timeout","30","ledger")
    need(eng("inspect","-f","{{.State.ExitCode}}",ledger_id)=="0")
    st("down")
    started=False
    need(not eng("ps","-aq") and vault_guard(vault)==(vault_id,protected_id))
    check_volumes(ledger)
    print("IIKO_CORE_PHYSICAL_OFF_INSTALL_OK RESTART_VERIFIED VOLUMES_RETAINED NO_RUNNING_CONTAINERS",flush=True)

try:
    main()
except BaseException:
    # Preserve evidence and new volumes. Stop only our exact verified ledger.
    if started and work is not None:
        try:
            cid=ledger_id or st("ps","-q","ledger")
            if re.fullmatch(r"[a-f0-9]{64}",cid):
                row,=json.loads(eng("inspect",cid))
                if row["Image"]==images.get("ledger") and row["Config"]["Labels"].get("com.docker.compose.project")==PROJECT:
                    eng("stop","--time","30",cid)
        except BaseException:
            pass
    print("OFF_INSTALL_HOLD_"+phase,flush=True)
    raise SystemExit(78) from None
PY
