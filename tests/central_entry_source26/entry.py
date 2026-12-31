"""Token-free public preparation and separately isolated SOURCE_BUILD_ONLY rehearsal."""
import concurrent.futures
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess as sp
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
AUTH = "c38418a3a908f80a6838cb773ed09adb0ed46704"
PORTABLE = "362a7bbef172778c4fbb62618fc9967838f45ade"
BASES = {
    "python": ("python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d",
               "sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666"),
    "postgres": ("postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57",
                 "sha256:4b444e65387d720c34e85ca9a6ae6b1c232d0d02d23f874dbaf8779a34c35359"),
}
ROLES = ("db","portal","probe","candidate")
SOURCE_PATHS = ("config.py","db.py","routes","utils","middleware","scripts","deploy/central_entry_off/gate.py",
                "deploy/sales_history_pilot_off/policy.py","deploy/sales_history_pilot_off/integration/seed.sql",
                "tests/central_entry_off/portal.py","tests/central_entry_off/probe.py","tests/central_entry_off/check.py")
ENV = {"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "DOCKER_BUILDKIT":"0",
       "GIT_CONFIG_NOSYSTEM":"1", "GIT_CONFIG_GLOBAL":"/dev/null", "GIT_TERMINAL_PROMPT":"0"}


def need(ok, what):
    if not ok:
        raise RuntimeError("HOLD " + what)


def git(*args):
    return sp.check_output(["git","-c","safe.directory="+str(REPO),"-C",REPO,*args],env=ENV)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def read(rev,path):
    return git("show",rev+":"+path)


def verify_source(rev):
    need(sys.flags.isolated and __debug__ and os.geteuid()==0, "root and python -I required")
    need(not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"), "use local Engine")
    need(bool(re.fullmatch(r"[a-f0-9]{40}",rev)) and git("rev-parse","HEAD").decode().strip()==rev, "source revision")
    for p in (Path(__file__), HERE/"Dockerfile", HERE/"wheels.json", HERE/"compose.json",
              REPO/"tests/central_entry_compat26/run.py"):
        need(not p.is_symlink() and p.read_bytes()==read(rev,p.relative_to(REPO).as_posix()),"changed source")
    for version in (AUTH,PORTABLE):
        need(git("cat-file","-t",version).strip()==b"commit","missing pinned input")


def docker(cfg,*args,**kwargs):
    return sp.check_output(["docker","--config",cfg,"--host=unix:///var/run/docker.sock",*args],env=ENV,**kwargs)


def exact_engine(cfg):
    need(docker(cfg,"version","--format","{{.Server.Version}}").strip()==b"26.1.5+dfsg1"
         and docker(cfg,"compose","version","--short").decode().strip().removeprefix("v")=="2.26.1-4","Docker/Compose version")


def private(path):
    s=path.lstat()
    need(stat.S_ISDIR(s.st_mode) and not path.is_symlink() and s.st_uid==0 and s.st_mode & 0o077==0
         and path==path.resolve(),"private root-owned directory at canonical path")


def check_label(cfg,tag,expected):
    info,=json.loads(docker(cfg,"image","inspect",tag))
    need(info["Id"]==expected and info["Os"]=="linux" and info["Architecture"]=="amd64","image identity")
    return info


def base_tag(role):
    return "wokker-source-base/"+role+":central-v1"


def check_bases(cfg):
    for role,(_,expected) in BASES.items():
        check_label(cfg,base_tag(role),expected)


class DenyRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("HOLD redirected wheel")


def wheel(row,dest,download):
    u=urlsplit(row["url"])
    name=Path(u.path).name
    need(u.scheme=="https" and u.netloc=="files.pythonhosted.org" and not u.query and not u.fragment
         and re.fullmatch(r"[a-zA-Z0-9_.+-]+\.whl",name) and 0<row["size"]<=32*1024**2
         and re.fullmatch(r"[0-9a-f]{64}",row["sha256"]), "wheel source")
    path=dest/name
    if download:
        # Exact reviewed CDN URLs only. No account, proxy credentials, redirect or package code.
        opener=build_opener(ProxyHandler({}),DenyRedirect())
        with opener.open(row["url"],timeout=30) as f, path.open("xb") as out:
            remaining=row["size"]
            while remaining:
                chunk=f.read(min(remaining,1<<20))
                need(chunk,"short wheel")
                out.write(chunk);remaining-=len(chunk)
            need(not f.read(1),"large wheel")
    need(not path.is_symlink() and path.is_file() and path.stat().st_size==row["size"] and sha(path)==row["sha256"],"wheel digest")
    return name


def wheelset(dest,download):
    rows=json.loads((HERE/"wheels.json").read_text())
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        names=list(executor.map(lambda r:wheel(r,dest,download),rows))
    need(len(names)==len(set(names))==len(rows) and set(names)=={p.name for p in dest.iterdir()},"wheel inventory")
    return "".join(r["name"]+"=="+r["version"]+" --hash=sha256:"+r["sha256"]+"\n" for r in rows)


def prepare(inputs,cfg):
    inputs.mkdir(mode=0o700)
    private(inputs)
    (inputs/"wheels").mkdir()
    wheelset(inputs/"wheels",True)
    for role,(ref,expected) in BASES.items():
        name=base_tag(role)
        if docker(cfg,"image","ls","-q",name).strip():
            check_label(cfg,name,expected)
        else:
            docker(cfg,"pull","--platform=linux/amd64",ref)
            check_label(cfg,ref,expected)
            docker(cfg,"image","tag",expected,name)
    check_bases(cfg)
    print("SOURCE_INPUTS_OK pinned public wheels and official base image IDs",flush=True)


def profile(dst):
    dst.mkdir(mode=0o700)
    helper=read(PORTABLE,"tests/portable_off/offline.py").decode().split("    def install(self, revision):")[0]
    old='("db", "iiko", "sales", "portal")'
    need(helper.count(old)==1 and helper.count("wokker-off/")==1,"transport interface")
    (dst/"transport.py").write_text(helper.replace(old,str(ROLES)).replace("wokker-off/","wokker-entry-source/"))
    (dst/"verify.py").write_bytes(read(AUTH,"tests/central_entry_off/verify.py"))
    (dst/"compose.json").write_bytes((HERE/"compose.json").read_bytes())


def image_tag(role,rev):
    return "wokker-entry-source/"+role+":"+rev


def receipt_image(cfg,role,row,rev):
    required={"tag","id"}
    need(type(row) is dict and set(row)==required and row["tag"]==image_tag(role,rev)
         and re.fullmatch("sha256:[a-f0-9]{64}",row["id"]), "source receipt image")
    info=check_label(cfg,row["tag"],row["id"])
    labels=info["Config"]["Labels"]
    need(labels["wokker.off"]==role and labels["wokker.source.off"]==AUTH and
         labels["org.opencontainers.image.revision"]==rev,"source labels")
    if role=="db":
        need("PG_MAJOR=17" in info["Config"]["Env"],"PG version")
    return row


def build(inputs,state,cfg,rev):
    exact_engine(cfg);check_bases(cfg);private(inputs)
    lock=wheelset(inputs/"wheels",False)
    state.mkdir(mode=0o700);private(state)
    need(shutil.disk_usage(state).free>3*1024**3,"minimum free space")
    for role in ROLES:
        need(not docker(cfg,"image","ls","-q",image_tag(role,rev)).strip(),"source tag already exists; do not overwrite")
    rows={}
    with tempfile.TemporaryDirectory(prefix="build-",dir=state) as d:
        ctx=Path(d);app=ctx/"app";app.mkdir()
        tracked=git("archive","--format=tar",AUTH,*SOURCE_PATHS)
        import io
        with tarfile.open(fileobj=io.BytesIO(tracked),mode="r:") as ar:
            for item in ar:
                path=Path(item.name)
                need(not path.is_absolute() and ".." not in path.parts and (item.isfile() or item.isdir()),"tracked source type")
                if item.isdir(): (app/path).mkdir(exist_ok=True,parents=True)
                else:
                    (app/path).parent.mkdir(exist_ok=True,parents=True)
                    with ar.extractfile(item) as f, (app/path).open("xb") as out:shutil.copyfileobj(f,out)
        # Working directories remain private to the builder. Within the archived public
        # source layer the non-root portal must have read/traverse permission.
        app.chmod(0o755)
        for obj in app.rglob("*"):
            obj.chmod(0o755 if obj.is_dir() else 0o644)
        pg=read(PORTABLE,"tests/portable_off/pg-off.sh").decode()
        need(pg.count("wokker_iiko_kernel_fixture")==1,"PG entrypoint")
        (ctx/"pg-off").write_text(pg.replace("wokker_iiko_kernel_fixture","sales_history_auth_fixture"))
        (ctx/"pg-off").chmod(0o755)
        shutil.copyfile(HERE/"Dockerfile",ctx/"Dockerfile")
        shutil.copytree(inputs/"wheels",ctx/"wheelhouse")
        (ctx/"locked-requirements.txt").write_text(lock)
        for role in ROLES:
            check_bases(cfg)
            name=image_tag(role,rev)
            docker(cfg,"build","--pull=false","--network=none","--platform=linux/amd64","--target",role,
                   "--memory=1536m","--cpu-period=100000","--cpu-quota=150000",
                   "--label","wokker.off="+role,"--label","wokker.source.off="+AUTH,
                   "--label","org.opencontainers.image.revision="+rev,"-q","-t",name,ctx)
            image_id=docker(cfg,"image","inspect","--format","{{.Id}}",name).decode().strip()
            rows[role]=receipt_image(cfg,role,{"tag":name,"id":image_id},rev)
    receipt={"kind":"SOURCE_BUILD_ONLY","build":rev,"auth":AUTH,"transport":PORTABLE,
             "wheel_lock":sha(HERE/"wheels.json"),"compose":sha(HERE/"compose.json"),"images":rows}
    with (state/"receipt.json").open("x") as f:json.dump(receipt,f,sort_keys=True)
    print("CENTRAL_SOURCE_BUILD_OK",rev,"separate local config IDs; not the #959 CI archive",flush=True)


def offline(state,cfg,rev):
    private(state);exact_engine(cfg)
    need({line.split(":",1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]}=={"lo"}
         and os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"),"private net namespace")
    receipt=state/"receipt.json"
    need(not receipt.is_symlink() and receipt.is_file() and receipt.stat().st_uid==0
         and receipt.stat().st_mode & 0o077==0,"private receipt")
    data=json.loads(receipt.read_text())
    rows=data.pop("images")
    need(set(rows)==set(ROLES) and data=={"kind":"SOURCE_BUILD_ONLY","build":rev,"auth":AUTH,"transport":PORTABLE,
         "wheel_lock":sha(HERE/"wheels.json"),"compose":sha(HERE/"compose.json")},"source receipt")
    for role,row in rows.items():receipt_image(cfg,role,row,rev)
    with tempfile.TemporaryDirectory(prefix="entry-src-") as d:
        dst=Path(d)/"kit";profile(dst);sys.path.insert(0,str(dst))
        import verify
        import transport
        spec=importlib.util.spec_from_file_location("entry26",REPO/"tests/central_entry_compat26/run.py")
        legacy=importlib.util.module_from_spec(spec);spec.loader.exec_module(legacy)
        legacy.attach_checked_init(verify,transport.identity)
        def local_images(lab,root,expected):
            need(root==dst and expected==rev,"unbound source profile")
            # In this explicitly separate path immutable LOCAL config IDs identify the
            # loaded images. No manifest or registry digest is synthesized or reported.
            images={}
            for role,row in rows.items():
                receipt_image(cfg,role,row,rev)
                images[role]={"role":role,"tag":row["tag"],"config":row["id"],
                              "manifest":None,"descriptor":None}
            return images
        verify.Rehearsal.load=local_images
        sys.argv=["verify.py","--synthetic",rev]
        verify.main()
    print("CENTRAL_SOURCE_ONLY_OK; not a live user, source report or artifact equivalence",flush=True)


def main():
    if len(sys.argv) not in (4,5):raise SystemExit("use --public-inputs inputs REV | --local-build inputs state REV | --synthetic state REV")
    cmd,rev=sys.argv[1],sys.argv[-1]
    verify_source(rev);os.umask(0o077)
    paths=[Path(os.path.abspath(a)) for a in sys.argv[2:-1]]
    need(all(p==p.resolve() for p in paths),"canonical directory paths")
    with tempfile.TemporaryDirectory(prefix="entry-docker-config-") as d:
        cfg=Path(d)
        if cmd=="--public-inputs" and len(paths)==1:prepare(paths[0],cfg)
        elif cmd=="--local-build" and len(paths)==2:build(*paths,cfg,rev)
        elif cmd=="--synthetic" and len(paths)==1:offline(paths[0],cfg,rev)
        else:raise SystemExit("OFF")


if __name__=="__main__":
    main()
