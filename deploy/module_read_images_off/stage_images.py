"""Three physical staged images, not a deployment. Build helpers only, no project starts."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess as sp
import sys
import tarfile

HERE=Path(__file__).resolve().parent
BASE_TAG="wokker-source-base/python:central-v1"
BASE_ID="sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666"
AUTH="c38418a3a908f80a6838cb773ed09adb0ed46704"
SOURCE_SHA="af6f10afa0fc6d8e1326a20fb523e0754d78bb8e3d319779083ff77ed7030f03"
WHEEL_SHA="0e546b0585e32f258f41b96f9b0ea7df88150c1aecdc57dfa328d921be139f38"
VERSION="971-"+SOURCE_SHA[:12]
ROLES={"control":(10005,11005,"/ctrl",512,0.75),"tabell":(10006,11006,"/tabell",256,0.25),"orders":(10007,11007,"/orders",256,0.25)}
ENV={"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin","DOCKER_BUILDKIT":"0","PYTHONDONTWRITEBYTECODE":"1"}
GUARD=b'import sys\nprint("HOLD MODULE_READER_STAGED_OFF: no activation path",file=sys.stderr)\nraise SystemExit(78)\n'

def need(ok,msg):
    if not ok: raise ValueError(msg)

def digest(raw):return hashlib.sha256(raw).hexdigest()

def regular(path,maximum):
    path=Path(path); need(path.resolve(strict=True)==path,"noncanonical input")
    fd=os.open(path,os.O_NOFOLLOW|os.O_NONBLOCK|os.O_RDONLY)
    with os.fdopen(fd,"rb") as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and not s.st_mode&0o022 and s.st_uid==0
             and 0<s.st_size<=maximum,"unsafe input file")
        data=f.read(maximum+1)
        need(len(data)==s.st_size,"input changed")
    return data

def private(path):
    path=Path(path);s=path.lstat()
    need(path==path.resolve(strict=True) and stat.S_ISDIR(s.st_mode) and s.st_uid==0
         and stat.S_IMODE(s.st_mode)==0o700,"private root-owned 0700 directory")

def tag(role):return "wokker-module-read-staged-off:"+VERSION+"-"+role

def docker(cfg,*args):
    return sp.check_output(["docker","--config",str(cfg),"--host=unix:///var/run/docker.sock",*map(str,args)],
                           env=ENV,timeout=420)

def info(cfg,name):
    row,=json.loads(docker(cfg,"image","inspect",name))
    return row

def empty_before_after(cfg):
    need(not docker(cfg,"ps","-aq").strip(),"HOLD existing containers; this kit is for empty Engine only")

def compose():
    services={}
    for role,(uid,gid,sock,mem,cpus) in ROLES.items():
        services[role]={"image":tag(role),"user":f"{uid}:{gid}","entrypoint":["python","-I","-B","/opt/reader-off/guard.py"],
                        "command":["--off"],"profiles":["closed-off"],"network_mode":"none","pull_policy":"never",
                        "restart":"no","read_only":True,"cap_drop":["ALL"],"security_opt":["no-new-privileges:true"],
                        "mem_limit":str(mem)+"m","cpus":cpus,"pids_limit":96,
                        "tmpfs":["/tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777"]}
    return {"services":services}

def files_from_archive(path):
    raw=regular(path,2*1024*1024)
    need(digest(raw)==SOURCE_SHA,"wrong public source archive")
    total=0;files={}
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:gz") as a:
        for x in a:
            n=x.name
            need(x.isfile() and n not in files and re.fullmatch(r"[a-zA-Z0-9_./-]+",n)
                 and ".." not in Path(n).parts and not n.startswith("/")
                 and (n.startswith("app/") or n.startswith("overlays/")) and 0<=x.size<1024*1024,"unsafe archive member")
            total+=x.size
            need(total<8*1024*1024,"source size")
            files[n]=a.extractfile(x).read()
    need(len(files)==280,"exact source member count")
    return files

def wheel_rows():
    raw=regular(HERE/"wheels.json",64*1024);need(digest(raw)==WHEEL_SHA,"wheel lock")
    rows=json.loads(raw)
    need(len(rows)==18,"wheel count")
    return rows

def wheel_inputs(source,rows,extra=None):
    private(source)
    if extra:private(extra)
    verified={}
    for row in rows:
        n=row["filename"]
        need(re.fullmatch(r"[a-zA-Z0-9_.-]+[.]whl",n),"wheel name")
        path=source/n
        if not path.exists() and extra:path=extra/n
        blob=regular(path,row["size"])
        need(len(blob)==row["size"] and digest(blob)==row["sha256"],"wheel mismatch "+n)
        verified[n]=blob
    return verified

def put(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as f:f.write(data)
    path.chmod(0o644)

def context(state,source,extra=None):
    rows=wheel_rows(); wheels=wheel_inputs(source,rows,extra)
    kit=files_from_archive(HERE/"read-source.tar.gz")
    # Validate everything before creating output. Root parent canonical, no overwrite.
    private(state.parent);state.mkdir(mode=0o700);private(state)
    ctx=state/"context";ctx.mkdir(mode=0o700)
    for name,payload in kit.items():put(ctx/name,payload)
    for name,payload in wheels.items():put(ctx/"wheels"/name,payload)
    put(ctx/"requirements-locked.txt","".join(x["name"]+"=="+x["version"]+" --hash=sha256:"+x["sha256"]+"\n" for x in rows).encode())
    put(ctx/"guard.py",GUARD)
    put(ctx/"base.Dockerfile",f'''FROM {BASE_TAG}
ENV PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /lab
COPY wheels/ /wheels/
COPY requirements-locked.txt /wheels/requirements.txt
RUN python -m pip --isolated --disable-pip-version-check install --no-index --no-deps --only-binary=:all: --require-hashes --no-cache-dir --no-compile --find-links=/wheels -r /wheels/requirements.txt && python -m pip --isolated --disable-pip-version-check check && python -B -c "import aiohttp,asyncpg,psycopg2,openpyxl,nh3; assert psycopg2.__version__.startswith('2.9.13')"
ENTRYPOINT ["python","-I","-B","-c","raise SystemExit(78)"]
CMD []
'''.encode())
    for role,(uid,gid,sock,mem,cpus) in ROLES.items():
        put(ctx/(role+".Dockerfile"),f'''FROM {tag("deps")}
COPY app/ /lab/
COPY overlays/{role}/ /lab/
COPY guard.py /opt/reader-off/guard.py
RUN install -d -o {uid} -g {gid} -m 2750 {sock} && chmod 0444 /opt/reader-off/guard.py && test -f /lab/{role}_peer.py && test ! -e /lab/.env
USER {uid}:{gid}
ENTRYPOINT ["python","-I","-B","/opt/reader-off/guard.py"]
CMD ["--off"]
'''.encode())
    put(state/"compose.OFF.json",(json.dumps(compose(),sort_keys=True,indent=2)+"\n").encode())
    return ctx

def build(state,source,extra=None):
    need(os.geteuid()==0 and sys.flags.isolated and __debug__,"root python -I")
    need(not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"),"only own local Engine")
    # Compare physical namespace before/after before creating any image.
    private(state.parent)
    need(shutil.disk_usage(state.parent).free>=3*1024**3,"3 GiB free required")
    ctx=context(state,source,extra)
    cli=state/"docker-cli";cli.mkdir(mode=0o700)
    need(docker(cli,"version","--format","{{.Server.Version}}").strip()==b"26.1.5+dfsg1","Debian Engine")
    need(docker(cli,"compose","version","--short").decode().strip().removeprefix("v")=="2.26.1-4","Compose 2.26.1-4")
    base=info(cli,BASE_TAG)
    need((base["Id"],base["Os"],base["Architecture"])==(BASE_ID,"linux","amd64"),"wrong pinned base config")
    empty_before_after(cli)
    for role in ["deps",*ROLES]:
        need(not docker(cli,"image","ls","-q",tag(role)).strip(),"no existing staging tag")
    images={}
    for role in ["deps",*ROLES]:
        need(info(cli,BASE_TAG)["Id"]==BASE_ID,"base changed")
        if role!="deps":need(info(cli,tag("deps"))["Id"]==images["deps"],"deps changed")
        file="base.Dockerfile" if role=="deps" else role+".Dockerfile"
        # Standard offline builder subprocesses only: immutable Dockerfiles and
        # exact public wheels. No Docker run/create/start/compose up in this operator.
        docker(cli,"build","--pull=false","--network=none","--platform=linux/amd64",
               "--rm","--force-rm","--memory=1536m","--cpu-period=100000","--cpu-quota=100000",
               "--label","wokker.stage.off="+role,"--label","wokker.source.off="+AUTH,
               "--label","wokker.source.sha256="+SOURCE_SHA,"-f",ctx/file,"-q","-t",tag(role),ctx)
        empty_before_after(cli)
        row=info(cli,tag(role));c=row["Config"]
        need(re.fullmatch(r"sha256:[a-f0-9]{64}",row["Id"]) and row["Os"]=="linux" and row["Architecture"]=="amd64"
             and c["Labels"]["wokker.stage.off"]==role and c["Labels"]["wokker.source.sha256"]==SOURCE_SHA
             and not c.get("ExposedPorts") and not c.get("Volumes"),"image metadata")
        if role in ROLES:
            u,g,*_=ROLES[role]
            need(c["User"]==f"{u}:{g}" and c["Entrypoint"]==["python","-I","-B","/opt/reader-off/guard.py"]
                 and c["Cmd"]==["--off"],"OFF guard")
        images[role]=row["Id"]
    receipt={"status":"THREE_READ_IMAGES_STAGED_OFF","source_sha256":SOURCE_SHA,"wheel_sha256":WHEEL_SHA,
             "auth_revision":AUTH,"images":images,"project_containers":0,"database_access":False,
             "ingress":False,"rights_changed":False,"project_started":False}
    put(state/"receipt.json",(json.dumps(receipt,sort_keys=True,indent=2)+"\n").encode())
    (state/"receipt.json").chmod(0o400)
    print(json.dumps(receipt,sort_keys=True))

if __name__=="__main__":
    try:
        need(len(sys.argv) in (4,5) and sys.argv[1]=="--build-off","--build-off NEW_ABSOLUTE_STATE ROOT_PRIVATE_WHEELS [ROOT_PRIVATE_EXTRA_WHEELS]")
        build(Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]) if len(sys.argv)==5 else None)
    except (OSError,ValueError,KeyError,sp.SubprocessError) as e:
        print("HOLD module reader image build:",type(e).__name__,file=sys.stderr);raise SystemExit(2)
