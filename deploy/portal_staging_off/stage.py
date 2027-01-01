"""Build-only source bundle. No network, DB, app import, container start or LIVE flag."""
from __future__ import annotations
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess as sp
import sys
import tarfile

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
APP_SOURCE="4aa7e94b119d3fe9bdafcd80822838a56b9d48f3"
PINS={"private_ingress_932":"a5186d909ee59d38fcdc69c71c7d17fafe541806",
      "actual_router_938":"ae1be51920c955d09a459f71cc553fcb0d4d5bbb",
      "native_split_1004":"f1e2e455dd1bc7848be99c2acb49c99548a455f7",
      "native_gate_1005":"99cfad01721b16a9e78fb1c0a1cf1e21b8373cf7","native_stage_1009":APP_SOURCE}
BASE_TAG="wokker-source-base/python:central-v1"
BASE_REF="python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d"
BASE_ID="sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666"
CODE=("stage.py","Dockerfile","guard.py","versions.json","compose-template.json")
ROOT_FILES=("app.py","config.py","db.py")
TREES=("assets","certs","frontend","middleware","routes","scripts","utils")
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","LC_ALL":"C",
     "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","DOCKER_BUILDKIT":"0"}
MARKER="PORTAL_FULL_IMAGE_STAGED_OFF_NO_RUNTIME_NO_DATABASE"

def need(ok):
    if not ok:raise ValueError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def pin(v,n=64):need(type(v)is str and re.fullmatch("[a-f0-9]{"+str(n)+"}",v));return v
def enc(v):return (json.dumps(v,sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n").encode()
def decode(b):
    def pairs(v):d=dict(v);need(len(d)==len(v));return d
    return json.loads(b,object_pairs_hook=pairs)
def canonical(p):
    p=Path(p);need(p.is_absolute() and p.resolve()==p and p!=Path("/") and "," not in str(p));return p
def private_dir(p):
    p=canonical(p);s=p.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700);return p
def public_source(p):
    s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and not s.st_mode&0o022);return p.read_bytes()
def local_file(p,private=False):
    p=canonical(p);s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022)
    if private:need(stat.S_IMODE(s.st_mode) in (0o400,0o600))
    return p.read_bytes()
def put(path,b):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as w:w.write(b);w.flush();os.fsync(w.fileno())
def git(*a):
    return sp.check_output(["git","-c","safe.directory="+str(REPO),"-C",str(REPO),*a],env=ENV,stderr=sp.DEVNULL,timeout=90)
def exact_revision(rev):
    need(sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__ and os.geteuid()==0
         and not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"))
    pin(rev,40);need(git("rev-parse","HEAD").decode().strip()==rev)
    # Exact committed executable and its private-build input templates, no working-tree overlay.
    for n in CODE:need(public_source(HERE/n)==git("show",rev+":"+str((HERE/n).relative_to(REPO))))
    for h in set(PINS.values()):need(git("cat-file","-t",h).strip()==b"commit")
    for p in ROOT_FILES+TREES:
        need(git("rev-parse",rev+":"+p)==git("rev-parse",APP_SOURCE+":"+p))
def selected(name):
    p=PurePosixPath(name);need(not p.is_absolute() and all(q not in ("",".","..") for q in p.parts))
    if any(q.startswith(".") for q in p.parts):return False
    if name in ROOT_FILES:return True
    if len(p.parts)<2 or p.parts[0] not in TREES:return False
    if p.parts[0] in ("middleware","routes","scripts","utils"):return p.suffix==".py"
    if p.parts[0]=="certs":return name=="certs/supabase-prod-ca-2021.crt"
    # Exact tracked frontend and public visual/font assets only; no DB dumps, private config, uploads or .env.
    return p.suffix.lower() in (".html",".css",".js",".mjs",".json",".webmanifest",".svg",".png",".jpg",".jpeg",".webp",".gif",".ico",".woff",".woff2",".ttf",".otf",".txt",".md",".mp4",".webm")
def app_files():
    raw=git("archive","--format=tar",APP_SOURCE,*ROOT_FILES,*TREES);need(len(raw)<40*1024*1024)
    out={}
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:") as t:
        for item in t:
            if item.isdir():continue
            need(item.isfile() and item.size<=8*1024*1024 and item.name not in out)
            if selected(item.name):
                f=t.extractfile(item);need(f is not None);b=f.read();need(len(b)==item.size);out[item.name]=b
    need(set(ROOT_FILES)<=out.keys() and len(out)>200 and all(k in out for k in ("routes/portal_session.py","utils/native_owner_pilot.py","frontend/sales.js")))
    return out
def context_files():
    out={"app/"+p:b for p,b in app_files().items()}
    for n in ("Dockerfile","guard.py","versions.json","compose-template.json"):out[n]=public_source(HERE/n)
    return out
def stage_receipt(rev,files):
    return dict(format="PORTAL_STAGED_SOURCE_ONLY_OFF",recipe_revision=rev,app_source=APP_SOURCE,source_pins=PINS,
                base_ref=BASE_REF,base_config_id=BASE_ID,files={n:sha(b) for n,b in sorted(files.items())},
                no_runtime_started=True,no_database_access=True,no_external_calls=True,no_business_data=True,
                fixture_ingress_not_full_production=True)
def source_stage(rev,destination):
    exact_revision(rev);dest=canonical(destination);private_dir(dest.parent);need(not dest.exists());dest.mkdir(mode=0o700)
    files=context_files()
    for n,b in files.items():
        p=dest/n;p.parent.mkdir(mode=0o700,parents=True,exist_ok=True);put(p,b)
    receipt=enc(stage_receipt(rev,files));put(dest/"source-receipt.json",receipt)
    print("PORTAL_EXACT_SOURCE_STAGED_OFF "+sha(receipt),flush=True)
def source_check(rev,destination,receipt_pin):
    exact_revision(rev);dest=private_dir(destination);files=context_files()
    receipt=local_file(dest/"source-receipt.json",True);need(sha(receipt)==pin(receipt_pin) and receipt==enc(stage_receipt(rev,files)))
    expected=set(files)|{"source-receipt.json"};actual=set()
    for p in dest.rglob("*"):
        s=p.lstat();need(s.st_uid==0 and not p.is_symlink() and not s.st_mode&0o022)
        if p.is_file():actual.add(p.relative_to(dest).as_posix())
        else:need(p.is_dir())
    need(actual==expected and all(local_file(dest/n,True)==b for n,b in files.items()))
    return files
def normalized(s):return re.sub(r"[-_.]+","-",s).lower()
def wheels(folder,manifest,manifest_pin):
    folder=private_dir(folder);raw=local_file(manifest,True);need(sha(raw)==pin(manifest_pin));m=decode(raw)
    need(set(m)=={"format","source_commit","independent_wheel_review_sha256","wheels"} and m["format"]=="reviewed-offline-cp311-linux-x86_64-wheels-v1"
         and m["source_commit"]==APP_SOURCE and pin(m["independent_wheel_review_sha256"]))
    want=decode(public_source(HERE/"versions.json"));need(want["source_commit"]==APP_SOURCE)
    wanted={x["name"]:x["version"] for x in want["packages"]};seen={};filenames=set()
    need(type(m["wheels"]) is list and len(m["wheels"])==len(wanted))
    for row in m["wheels"]:
        need(set(row)=={"name","version","filename","sha256","size"} and row["name"] in wanted and row["version"]==wanted[row["name"]] and row["name"] not in seen)
        n=row["filename"];need(type(n)is str and re.fullmatch(r"[A-Za-z0-9_.+-]+\.whl",n) and n not in filenames)
        parts=n[:-4].split("-");need(len(parts)>=5 and normalized(parts[0])==row["name"] and parts[1]==row["version"])
        p=folder/n;s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022
             and type(row["size"])is int and 0<row["size"]<=150*1024*1024 and s.st_size==row["size"])
        with p.open("rb") as f:actual=hashlib.file_digest(f,"sha256").hexdigest()
        need(actual==pin(row["sha256"]));seen[row["name"]]=row;filenames.add(n)
    need(set(seen)==set(wanted) and {p.name for p in folder.iterdir()}==filenames)
    return folder,seen,raw
def offline_docker(config,*a,timeout=60):
    return sp.check_output(["docker","--config",str(config),"--host=unix:///var/run/docker.sock",*map(str,a)],env=ENV,stderr=sp.DEVNULL,timeout=timeout)
def engine(config):
    need(offline_docker(config,"version","--format","{{.Server.Version}}").strip()==b"26.1.5+dfsg1"
         and offline_docker(config,"compose","version","--short").decode().strip().removeprefix("v")=="2.26.1-4")
    base,=decode(offline_docker(config,"image","inspect",BASE_TAG))
    need(base["Id"]==BASE_ID and base["Architecture"]=="amd64" and base["Os"]=="linux")
def image_record(row,tag,rev,source_pin,manifest_pin):
    c=row["Config"]
    need(row["Architecture"]=="amd64" and row["Os"]=="linux" and tag in row["RepoTags"]
         and c["User"]=="10003:11003" and c["Entrypoint"]==["python","-I","-B","/opt/portal-off/guard.py"] and c["Cmd"]==["--off"]
         and not c.get("ExposedPorts") and not c.get("Healthcheck") and not c.get("Volumes"))
    labels=c["Labels"];need(labels["org.wokker.mode"]=="OFF_BUILD_ONLY" and labels["org.wokker.app-source"]==APP_SOURCE
          and labels["org.wokker.recipe"]==rev and labels["org.wokker.source-receipt"]==source_pin and labels["org.wokker.wheel-review"]==manifest_pin)
    need(not any(re.match(r"^(DATABASE_URL|ADMIN_PASSWORD|WOKKER_PORTAL_SESSION_SECRET|IIKO_|TELEGRAM_|VAPID_|SENTRY_DSN)",x) for x in c["Env"]))
    need(re.fullmatch("sha256:[a-f0-9]{64}",row["Id"]))
    return row["Id"]
def compose_profile(tag):
    o=decode(public_source(HERE/"compose-template.json"));need(o["services"]["portal"]["image"]=="EXACT_LOCAL_TAG")
    o["services"]["portal"]["image"]=tag;return o
def compose_check(o,tag):
    need(set(o["services"])=={"portal"} and not o.get("volumes") and not o.get("secrets") and not o.get("configs"))
    s=o["services"]["portal"];need(s["image"]==tag and s["network_mode"]=="none" and s["profiles"]==["closed-off"]
         and s["pull_policy"]=="never" and s["restart"]=="no" and s["read_only"] is True and s["user"]=="10003:11003"
         and s["command"]==["--off"] and s["cap_drop"]==["ALL"] and s["security_opt"]==["no-new-privileges:true"]
         and not any(s.get(k) for k in ("ports","expose","volumes","secrets","configs","environment","env_file","build","privileged","devices","depends_on","network_mode_host")))
def build(rev,source,sourcepin,folder,manifest,manifestpin,destination):
    files=source_check(rev,source,sourcepin);folder,rows,raw=wheels(folder,manifest,manifestpin)
    dest=canonical(destination);private_dir(dest.parent);need(not dest.exists())
    # No app process or service is launched by this operator. All build RUNs
    # are offline pip installation/validation only, with public source wheels.
    dest.mkdir(mode=0o700);cli=dest/"cli";cli.mkdir(mode=0o700)
    engine(cli);before=offline_docker(cli,"ps","-aq")
    tag="wokker-portal-staged-off:"+rev[:12]
    p=sp.run(["docker","--config",str(cli),"--host=unix:///var/run/docker.sock","image","inspect",tag],env=ENV,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=15)
    need(p.returncode!=0)
    ctx=dest/"context";ctx.mkdir(mode=0o700)
    for n,b in files.items():
        p=ctx/n;p.parent.mkdir(mode=0o700,parents=True,exist_ok=True);put(p,b)
    wh=ctx/"wheelhouse";wh.mkdir(mode=0o700)
    for row in rows.values():
        p=wh/row["filename"];shutil.copyfile(folder/p.name,p);p.chmod(0o600)
        with p.open("rb") as f:need(hashlib.file_digest(f,"sha256").hexdigest()==row["sha256"])
    lock="".join(f"{n}=={r['version']} --hash=sha256:{r['sha256']}\n" for n,r in sorted(rows.items())).encode()
    put(ctx/"requirements-locked.txt",lock)
    need(shutil.disk_usage(dest).free>=4*1024**3)
    sp.run(["docker","--config",str(cli),"--host=unix:///var/run/docker.sock","build","--network","none","--pull=false","--rm","--force-rm",
        "--label","org.wokker.mode=OFF_BUILD_ONLY","--label","org.wokker.app-source="+APP_SOURCE,"--label","org.wokker.recipe="+rev,
        "--label","org.wokker.source-receipt="+sourcepin,"--label","org.wokker.wheel-review="+manifestpin,"-t",tag,str(ctx)],
        env=ENV,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=900,check=True)
    row,=decode(offline_docker(cli,"image","inspect",tag));iid=image_record(row,tag,rev,sourcepin,manifestpin);engine(cli)
    compose=compose_profile(tag);compose_check(compose,tag);put(dest/"compose.json",enc(compose))
    rendered=decode(offline_docker(cli,"compose","--project-name","wokker-portal-staged-off","--profile","closed-off","-f",dest/"compose.json","config","--format","json"))
    compose_check(rendered,tag)
    need(offline_docker(cli,"ps","-aq")==before)
    receipt=dict(format="PORTAL_IMAGE_BUILT_OFF_NOT_STARTED",recipe_revision=rev,app_source=APP_SOURCE,source_receipt_sha256=sourcepin,
         wheel_review_sha256=manifestpin,base_config_id=BASE_ID,local_config_id=iid,tag=tag,compose_sha256=sha(enc(compose)),
         no_runtime_started=True,no_database_access=True,no_external_calls=True,no_public_ingress=True)
    put(dest/"build-receipt.json",enc(receipt));print("PORTAL_FULL_IMAGE_BUILT_OFF_NO_START "+sha(enc(receipt)),flush=True)
def main(a):
    if len(a)==1:print("PORTAL_STAGING_OPERATOR_OFF_NO_PROVIDER_NO_DATABASE");return
    if len(a)==4 and a[1]=="--stage-source":source_stage(a[2],a[3])
    elif len(a)==5 and a[1]=="--check-source":source_check(*a[2:]);print("PORTAL_EXACT_SOURCE_CHECK_OFF_OK")
    elif len(a)==8 and a[1]=="--check-build-inputs":
        source_check(*a[2:5]);wheels(*a[5:8]);print("PORTAL_SOURCE_AND_REVIEWED_WHEELS_OFF_OK_NO_BUILD")
    elif len(a)==9 and a[1]=="--build-only":build(*a[2:])
    else:raise ValueError("HOLD")
if __name__=="__main__":
    os.umask(0o077)
    try:main(sys.argv)
    except BaseException:print("PORTAL_STAGING_HOLD_NO_START",flush=True);raise SystemExit(78) from None
