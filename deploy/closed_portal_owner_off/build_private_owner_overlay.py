"""Exact source overlay build ONLY on independently verified #1017 local image.

No pull, registry, network build, container start, deployment or DB. Root
operator supplies existing locally verified image ID and exact fetched Git
revision. Ordinary image entry remains inert/HOLD. Actual runtime separate.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import tempfile

REV="2d2d6c5a4d7ef06b6793c4bee82b42ef84df2747"
NEW_TAG="wokker-private-owner-off/runtime:"+REV
PINS={
 "routes/portal_control.py":"bb00122766981456eb5dbc8d748d44434073ef51",
 "routes/portal_pilot.py":"4f6e21f9350f62f6f7322896d58b8dfa548555e9",
 "routes/portal_timesheet.py":"d11c8dd4fa2343b4c80e4f84394babcf81a2f5d1",
 "routes/procurement.py":"f2c91b92346dcafaaf3615cbbeeaf00d4b59ae14",
 "routes/timesheet.py":"4fd091f7735c179c8f6de696f49bcd9a60a564da",
 "utils/closed_read_gateway_off.py":"68e88cd427c67386728f158d292febcccdf3273f",
 "deploy/closed_portal_owner_off/launcher.py":"76ad2a1929bd222040f5f617066762fb496b381f",
 "deploy/closed_portal_owner_off/private_owner_runtime.py":"da7e79ff05567ac43e8e41a5cb018c96f3758ad4",
}
ENTRY=["python","-I","-B","/app/deploy/closed_portal_owner_off/launcher.py"]
class Hold(Exception):pass
def need(ok):
    if not ok:raise Hold()
def sha(b):return hashlib.sha256(b).hexdigest()
def git_blob(b):return hashlib.sha1(("blob "+str(len(b))+"\0").encode()+b).hexdigest()

def environment(cfg):
    return {"PATH":"/usr/bin:/usr/sbin:/bin","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
      "GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0","GIT_OPTIONAL_LOCKS":"0",
      "DOCKER_CONFIG":str(cfg),"DOCKER_HOST":"unix:///var/run/docker.sock","DOCKER_BUILDKIT":"0"}
def command(args,env,timeout=20,allow_missing=False):
    r=sp.run(args,env=env,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=timeout)
    if allow_missing and r.returncode!=0:return None
    need(r.returncode==0)
    return r.stdout
def source(checkout,env):
    cmd=["/usr/bin/git","-C",str(checkout)]
    command(cmd+["cat-file","-e",REV+"^{commit}"],env)
    files={}
    for path,pin in PINS.items():
        b=command(cmd+["show",REV+":"+path],env)
        need(git_blob(b)==pin and len(b)<2*1024*1024)
        files[path]=b
    return files

def image(dock,tag,env,allow_missing=False):
    raw=command(dock+["image","inspect",tag],env,allow_missing=allow_missing)
    if raw is None:return None
    d=json.loads(raw);need(type(d) is list and len(d)==1)
    return d[0]
def dockerfile(base):
    need(re.fullmatch(r"[a-z0-9][a-z0-9._/-]*:[a-z0-9][a-z0-9._-]{0,127}",base) is not None)
    return ("FROM "+base+"\nCOPY routes/ /app/routes/\nCOPY utils/ /app/utils/\n"
       "COPY deploy/closed_portal_owner_off/ /app/deploy/closed_portal_owner_off/\n"
       'LABEL org.wokker.private-owner-overlay="'+REV+'"\n'
       "ENTRYPOINT "+json.dumps(ENTRY,separators=(",",":"))+"\nCMD []\n").encode()

def main():
    a=argparse.ArgumentParser(description="Build fixed inert private owner overlay; never start")
    a.add_argument("--source-git",required=True)
    a.add_argument("--base-tag",required=True)
    a.add_argument("--expected-base-id",required=True)
    a.add_argument("--output-dir",required=True)
    a.add_argument("--build-only",action="store_true")
    v=a.parse_args()
    need(os.getuid()==os.geteuid()==0 and v.build_only)
    need(re.fullmatch(r"sha256:[a-f0-9]{64}",v.expected_base_id) is not None)
    os.umask(0o077)
    out=Path(v.output_dir);need(out.is_absolute() and out.resolve(strict=True)==out)
    st=out.stat(follow_symlinks=False)
    need(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==0o700 and not list(out.iterdir()))
    checkout=Path(v.source_git)
    need(checkout.is_absolute() and checkout.resolve(strict=True)==checkout and checkout.is_dir())
    ctx=out/"context";ctx.mkdir(mode=0o700)
    cfg=out/"docker-config";cfg.mkdir(mode=0o700)
    env=environment(cfg);dock=["/usr/bin/docker","--config",str(cfg),"--host","unix:///var/run/docker.sock"]
    before=command(dock+["ps","-aq","--no-trunc"],env)
    b=image(dock,v.base_tag,env)
    need(b["Id"]==v.expected_base_id and b.get("Os")=="linux" and b.get("Architecture")=="amd64")
    need(not b["Config"].get("ExposedPorts") and not b["Config"].get("Volumes"))
    need(image(dock,NEW_TAG,env,allow_missing=True) is None)
    files=source(checkout,env)
    for path,data in files.items():
        f=ctx/path;f.parent.mkdir(parents=True,exist_ok=True)
        with f.open("xb") as w:w.write(data)
    df=dockerfile(v.base_tag)
    with (ctx/"Dockerfile").open("xb") as f:f.write(df)
    command(dock+["build","--network","none","--pull=false","--platform","linux/amd64","-t",NEW_TAG,str(ctx)],
      env,timeout=180)
    after=command(dock+["ps","-aq","--no-trunc"],env)
    result=image(dock,NEW_TAG,env)
    need(before==after and image(dock,v.base_tag,env)["Id"]==v.expected_base_id)
    need(result.get("Os")=="linux" and result.get("Architecture")=="amd64")
    c=result["Config"]
    need(c.get("Entrypoint")==ENTRY and not c.get("Cmd") and not c.get("ExposedPorts") and not c.get("Volumes")
         and c.get("Labels",{}).get("org.wokker.private-owner-overlay")==REV)
    receipt=dict(format="PRIVATE_OWNER_OVERLAY_BUILD_ONLY_V1",source_revision=REV,base_tag=v.base_tag,
         base_config_id=v.expected_base_id,tag=NEW_TAG,local_config_id=result["Id"],dockerfile_sha256=sha(df),
         source_file_sha256={k:sha(x) for k,x in files.items()},source_blob_pins=PINS,
         containers_unchanged=True,public_ingress=False,runtime_started=False,activation="HOLD")
    with (out/"overlay-receipt.json").open("x",encoding="utf-8") as f:
        json.dump(receipt,f,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())
    print("PRIVATE_OWNER_OVERLAY_BUILD_ONLY_INERT_ENTRY_OK")
    print("HOLD_RUNTIME_ROLE_PEER_APPROVAL_AND_NATIVE_SMOKE")
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except (Hold,OSError,ValueError,TypeError,KeyError,sp.SubprocessError):
        print("HOLD_PRIVATE_OWNER_OVERLAY_BUILD_REVIEW")
        raise SystemExit(78)
