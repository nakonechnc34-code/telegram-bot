"""Staging only. No project container, volume, network, DB or runtime start."""
from hashlib import sha256
from pathlib import Path
import json
import os
import platform
import re
import shutil
import stat
import subprocess as sp
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[2]
PROFILE="91bd5f0c21343215f4e3d12f1957531e08e708b0"
PREVIOUS="227291f8b61de73a0f1cd10f67f7c0d0718f45af"
UI="86f9120bff7524c1fc996be3bdb57de34e34e5d0"
LEGACY="60b65f76b4568f2344edcb8b982a6561c6f928de"
BASE_TAG="wokker-source-base/python:central-v1"
BASE_ID="sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666"
BASE_REF="python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d"
WHEEL="psycopg2_binary-2.9.13-cp311-cp311-manylinux2014_x86_64.manylinux_2_17_x86_64.whl"
WHEEL_SHA="930e7e58b33a4f9c39e7532d7a40147925cf3372baed4229cbebe0cf3ba9ce6b"
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "DOCKER_BUILDKIT":"0","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}
ROLES=("current","archive")
ENTRY={
 "current":["python","-I","-B","-c","import sys;sys.path.insert(0,'/lab');from deploy.current_sales_private.reader import main;raise SystemExit(main())"],
 "archive":["python","-I","-B","-c","import sys;sys.path.insert(0,'/lab');from deploy.sales_archive_private.projection import main;raise SystemExit(main())"],
}
# Source pack only, never executable as a standalone portal. Shared central
# authority/dependencies remain in the independently qualified gateway.
PACK=("routes/portal_sales.py","routes/sales.py","routes/sales_daily_report.py",
      "routes/sales_manual_turnover.py","routes/sales_rating_board.py",
      "routes/sales_rating_goals.py","routes/sales_rating_products.py",
      "frontend/portal-sales.css","frontend/portal-sales.html","frontend/portal-sales.js",
      "frontend/sales-mobile-192.png","frontend/sales-mobile-512.png",
      "frontend/sales-mobile-current.css","frontend/sales-mobile-current.js",
      "frontend/sales-mobile.css","frontend/sales-mobile.html","frontend/sales-mobile.js",
      "frontend/sales-mobile.webmanifest","frontend/sales-v47.css","frontend/sales.css","frontend/sales.html","frontend/sales.js",
      "utils/portal_sales_mount.py","utils/sales_check_values.py","utils/sales_directory.py",
      "utils/sales_executive_compact.py","utils/sales_hourly_plan.py","utils/sales_monthly_plan.py",
      "utils/sales_overview_bridge.py","utils/sales_product_rating.py","utils/sales_read_service_db.py",
      "utils/sales_restaurant_status.py","deploy/current_sales_private","deploy/sales_archive_private",
      "deploy/sales_history_pilot_off/policy.py")
HEX=re.compile(r"[0-9a-f]{64}")
REV=re.compile(r"[0-9a-f]{40}")
IID=re.compile(r"sha256:[0-9a-f]{64}")


def need(ok):
    if not ok:raise RuntimeError("HOLD")


def digest(raw):return sha256(raw).hexdigest()


def canonical(v):return (json.dumps(v,sort_keys=True,separators=(",",":"))+"\n").encode()


def git(*a):
    return sp.check_output(["git","-c","safe.directory="+str(ROOT),"-C",str(ROOT),*a],env=ENV,timeout=30)


def pin(v,pattern=HEX):
    need(type(v) is str and pattern.fullmatch(v));return v


def file(path,limit):
    p=Path(path);need(p.is_absolute() and p.resolve()==p)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        m=os.fstat(f.fileno())
        need(stat.S_ISREG(m.st_mode) and m.st_nlink==1 and 0<m.st_size<=limit)
        raw=f.read(limit+1)
    need(len(raw)==m.st_size);return raw


def private(p):
    p=Path(p);s=p.lstat()
    need(p.is_absolute() and p.resolve()==p and stat.S_ISDIR(s.st_mode)
         and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700)
    return p


def write(p,raw):
    with p.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())


class Engine:
    def __init__(self,cfg):self.cfg=str(cfg)
    def cmd(self,*a,timeout=600):
        return sp.check_output(["docker","--config",self.cfg,"--host=unix:///var/run/docker.sock",*map(str,a)],
                               env=ENV,timeout=timeout,stderr=sp.DEVNULL)
    def image(self,id):
        row,=json.loads(self.cmd("image","inspect",id));return row
    def tag(self,role,rev):return "wokker-sales-stage-off/"+role+":"+rev
    def base(self):
        r=self.image(BASE_TAG);need(r["Id"]==BASE_ID and r["Os"]=="linux" and r["Architecture"]=="amd64")
    def inventory(self):
        # No inspection of environment variables, mounts or application data.
        ids=self.cmd("ps","-aq","--no-trunc").split()
        rows=tuple(sorted((i.decode(),self.cmd("inspect","-f","{{.Id}}|{{.Image}}|{{.State.Status}}|{{.State.StartedAt}}",i.decode()).strip()) for i in ids))
        return rows,tuple(sorted(self.cmd("volume","ls","-q").split())),tuple(sorted(self.cmd("network","ls","-q","--no-trunc").split()))
    def guard(self,where,for_build=False):
        need(self.cmd("version","--format","{{.Server.Version}}").strip()==b"26.1.5+dfsg1"
             and self.cmd("compose","version","--short").decode().strip().removeprefix("v")=="2.26.1-4")
        self.base()
        if for_build:
            root=Path(self.cmd("info","--format","{{.DockerRootDir}}").decode().strip())
            need(root.is_absolute() and root.is_dir()
                 and shutil.disk_usage(root).free>=5*1024**3 and shutil.disk_usage(where).free>=2*1024**3)
            mem=dict((l.split(":")[0],int(l.split()[1])) for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith(("MemAvailable:","SwapTotal:")))
            need(mem.get("MemAvailable",0)>=2*1024**2 and len(os.sched_getaffinity(0))>=2)
    def lookup(self,role,rev):
        tag=self.tag(role,rev)
        ids=self.cmd("image","ls","-q","--no-trunc",tag).split()
        if not ids:return None
        need(len(ids)==1);r=self.image(tag);cfg=r["Config"];labels=cfg.get("Labels") or {}
        need(r["Id"].encode()==ids[0] and IID.fullmatch(r["Id"]) and r["Os"]=="linux" and r["Architecture"]=="amd64"
             and all(labels.get(k)==v for k,v in {"wokker.sales.stage":"OFF","wokker.sales.role":role,
                 "org.opencontainers.image.revision":rev}.items())
             and cfg["User"]=="10002:11002" and cfg["Entrypoint"]==ENTRY[role]
             and cfg.get("Cmd") in ([],None) and not cfg.get("ExposedPorts") and not cfg.get("Volumes")
             and not any(x.split("=")[0].startswith(("PG","IIKO","WOKKER","DATABASE","TELEGRAM")) for x in cfg.get("Env",[]))
             and type(r["Size"]) is int and 0<r["Size"]<512*1024**2)
        return {"tag":tag,"id":r["Id"],"bytes":r["Size"]}
    def remove(self,row):
        users=self.cmd("ps","-aq","--no-trunc","--filter","ancestor="+row["id"]).split()
        need(not users);self.cmd("image","rm","--no-prune",row["tag"])


def guard(rev):
    need(sys.flags.isolated and os.getuid()==os.geteuid()==0
         and not any(k in os.environ for k in ("DOCKER_HOST","DOCKER_CONTEXT","DOCKER_TLS_VERIFY","DOCKER_CERT_PATH","DATABASE_URL","PGHOST","PGPASSWORD","IIKO_API_KEY","TELEGRAM_BOT_TOKEN"))
         and platform.machine()=="x86_64" and platform.freedesktop_os_release().get("ID")=="debian"
         and platform.freedesktop_os_release().get("VERSION_ID")=="13"
         and {l.split(":")[0].strip() for l in Path("/proc/net/dev").read_text().splitlines()[2:]}=={"lo"}
         and os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"))
    pin(rev,REV)
    need(git("rev-parse","HEAD").decode().strip()==rev and not git("status","--porcelain","--untracked-files=no").strip())
    need(Path(__file__).read_bytes()==git("show",rev+":deploy/sales_stage_off/stage.py"))
    # Shallow public checkout: pin actual previous tested source bytes rather
    # than depending on downloading its entire 29-commit history.
    need(git("cat-file","-t",PREVIOUS).strip()==b"commit"
         and not git("diff","--name-only",PREVIOUS,rev,"--",*PACK)
         and git("cat-file","-t",PROFILE).strip()==b"commit")


def source_pack(rev):
    need(tuple(PACK)==tuple(dict.fromkeys(PACK)))
    raw=git("archive","--format=tar",rev,*PACK)
    need(0<len(raw)<32*1024**2)
    return raw


def profile_pack():
    raw=git("archive","--format=tar",PROFILE,"utils/modular_iiko_kernel.py","utils/modular_sales_kernel.py")
    need(0<len(raw)<2*1024**2)
    return raw


def context(role,dst,wheel,rev):
    if role=="current":
        sp.run([sys.executable,"-I",str(ROOT/"deploy/current_sales_private/prepare_reader.py"),
                "--materialize",rev,str(wheel),str(dst)],env=ENV,cwd=ROOT,check=True,timeout=30,stdout=sp.DEVNULL)
        p=dst/"Dockerfile";raw=p.read_text()
        need(raw.startswith("FROM "+BASE_REF+"\n") and raw.count(BASE_REF)==1)
        p.write_text(raw.replace(BASE_REF,BASE_TAG,1))
    else:
        dst.mkdir(mode=0o700);(dst/"wheels").mkdir()
        write(dst/"wheels"/WHEEL,file(wheel,4281172))
        write(dst/"requirements.txt",f"psycopg2-binary==2.9.13 --hash=sha256:{WHEEL_SHA}\n".encode())
        package=dst/"app/deploy/sales_archive_private";package.mkdir(parents=True)
        for name in ("common.py","projection.py"):
            write(package/name,git("show",rev+":deploy/sales_archive_private/"+name))
        raw=git("show",rev+":deploy/current_sales_private/Dockerfile.reader").decode()
        need(raw.startswith("FROM "+BASE_REF+"\n") and raw.count(BASE_REF)==1
             and raw.count("from deploy.current_sales_private.reader import main;raise SystemExit(main())")==1)
        raw=raw.replace(BASE_REF,BASE_TAG,1).replace("from deploy.current_sales_private.reader import main;raise SystemExit(main())",
              "from deploy.sales_archive_private.projection import main;raise SystemExit(main())",1)
        write(dst/"Dockerfile",raw.encode())
    need(digest(file(dst/"wheels"/WHEEL,4281172))==WHEEL_SHA)
    # No private row or source/portal/worker configuration in reader contexts.
    for p in dst.rglob("*"):
        need(not p.is_symlink())
        p.chmod(0o755 if p.is_dir() else 0o644)


def expected(rev):
    return {"format":"SALES_STAGE_OFF_V1","mode":"OFF_NO_START","build":rev,"current_profile":PROFILE,
            "historical_scope_contract":PREVIOUS,"mobile_ui":UI,"legacy_fixture":LEGACY,
            "base":BASE_ID,"wheel_sha256":WHEEL_SHA}


def saved(state,rev,pin_sha):
    p=state/"receipt.json";raw=file(p,16384)
    need(p.stat().st_uid==0 and stat.S_IMODE(p.stat().st_mode)==0o600 and digest(raw)==pin(pin_sha))
    v=json.loads(raw);need(canonical(v)==raw and type(v) is dict)
    core=expected(rev)
    need(set(v)==set(core)|{"source_pack_sha256","profile_pack_sha256","images"} and all(v[k]==x for k,x in core.items()))
    pack=state/"sales-source.tar"
    need(pack.stat().st_uid==0 and stat.S_IMODE(pack.stat().st_mode)==0o600
         and digest(file(pack,32*1024**2))==v["source_pack_sha256"]==digest(source_pack(rev)))
    p=state/"read-contract-source.tar"
    need(p.stat().st_uid==0 and stat.S_IMODE(p.stat().st_mode)==0o600
         and digest(file(p,2*1024**2))==v["profile_pack_sha256"]==digest(profile_pack()))
    need(set(v["images"])==set(ROLES))
    return v


def check(e,state,rev,pin_sha,rollback=False):
    v=saved(state,rev,pin_sha);e.guard(state);before=e.inventory()
    rows={}
    for role in ROLES:
        row=e.lookup(role,rev)
        need((row is None and rollback) or row==v["images"][role])
        rows[role]=row
    if rollback:
        for role in ROLES:
            if rows[role]:
                need(e.lookup(role,rev)==rows[role]);e.remove(rows[role])
        need(all(e.lookup(role,rev) is None for role in ROLES))
    need(e.inventory()==before)
    print("SALES_STAGE_ROLLBACK_OK_NO_RUNTIME_CHANGE" if rollback else "SALES_STAGE_READY_OFF_NO_RUNTIME")


def stage(e,wheel,state,rev):
    need(state.is_absolute() and state.resolve()==state and not state.exists())
    private(state.parent);e.guard(state.parent,True)
    wheel=Path(wheel);raw=file(wheel,4281172)
    need(wheel.name==WHEEL and len(raw)==4281172 and digest(raw)==WHEEL_SHA)
    before=e.inventory();need(all(e.lookup(r,rev) is None for r in ROLES))
    state.mkdir(mode=0o700);rows={}
    try:
        # Receipt written only after both exact builds, source pack and full
        # unchanged runtime inventory. No fixture or actual process starts.
        with tempfile.TemporaryDirectory(prefix="build-",dir=state) as d:
            root=Path(d);sealed=root/WHEEL;write(sealed,raw)
            for role in ROLES:
                e.base();dst=root/role;context(role,dst,sealed,rev)
                e.cmd("build","--pull=false","--network=none","--platform=linux/amd64","--force-rm",
                      "--memory=768m","--cpu-period=100000","--cpu-quota=150000",
                      "--label","wokker.sales.stage=OFF","--label","wokker.sales.role="+role,
                      "--label","org.opencontainers.image.revision="+rev,"-q","-t",e.tag(role,rev),dst)
                rows[role]=e.lookup(role,rev);need(rows[role]);e.base()
        need(e.inventory()==before)
        pack=source_pack(rev);write(state/"sales-source.tar",pack)
        profile=profile_pack();write(state/"read-contract-source.tar",profile)
        data=canonical(expected(rev)|{"source_pack_sha256":digest(pack),"profile_pack_sha256":digest(profile),"images":rows})
        write(state/"receipt.json",data)
        print("SALES_STAGE_BUILT_OFF",digest(data),flush=True)
    except BaseException:
        for role in ROLES:
            # Remove only our own exact stage tags (never a neighbor/base), even
            # if a build command completed immediately before an interruption.
            row=e.lookup(role,rev)
            if row:
                try:e.remove(row)
                except Exception:pass
        need(e.inventory()==before)
        raise


def main():
    if len(sys.argv)==1:print("SALES_STAGE_OFF_NO_ACTION");return
    need(len(sys.argv)==5)
    op,arg,state,rev=sys.argv[1:];guard(rev);os.umask(0o077)
    state=Path(state);need(state.is_absolute() and state.resolve()==state)
    with tempfile.TemporaryDirectory(prefix="sales-stage-config-") as cfg:
        e=Engine(cfg)
        if op=="--stage":stage(e,Path(arg),state,rev)
        elif op in ("--check","--rollback"):check(e,private(state),rev,arg,op=="--rollback")
        else:raise ValueError()


if __name__=="__main__":
    try:main()
    except (Exception,KeyboardInterrupt):print("SALES_STAGE_HOLD");raise SystemExit(78) from None
