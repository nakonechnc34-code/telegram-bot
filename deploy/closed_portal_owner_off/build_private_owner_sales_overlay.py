"""Exact Sales source overlay BUILD ONLY atop independently verified #1064 owner image.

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

REV="6eb8042ef0c94b618f9ad2919b28684d9c4d0b46"
BASE_REV="2d2d6c5a4d7ef06b6793c4bee82b42ef84df2747"
BASE_TAG="wokker-private-owner-off/runtime:"+BASE_REV
NEW_TAG="wokker-private-owner-sales-off/runtime:"+REV
PINS={
 "routes/portal_control.py": "bb00122766981456eb5dbc8d748d44434073ef51",
 "routes/portal_pilot.py": "4f6e21f9350f62f6f7322896d58b8dfa548555e9",
 "routes/portal_timesheet.py": "d11c8dd4fa2343b4c80e4f84394babcf81a2f5d1",
 "routes/procurement.py": "f2c91b92346dcafaaf3615cbbeeaf00d4b59ae14",
 "routes/timesheet.py": "4fd091f7735c179c8f6de696f49bcd9a60a564da",
 "utils/closed_read_gateway_off.py": "68e88cd427c67386728f158d292febcccdf3273f",
 "deploy/closed_portal_owner_off/launcher.py": "c20e9bb19bc4209db5f90e78effe481bb59096e8",
 "deploy/closed_portal_owner_off/private_owner_runtime.py": "da7e79ff05567ac43e8e41a5cb018c96f3758ad4",
 "deploy/closed_portal_owner_off/sales_private_mount.py": "2641100db018f10750357c1c7b7ec50eb056bccb",
 "deploy/closed_portal_owner_off/private_sales_owner_runtime.py": "29163cb4fae372bf437679cc40b08c0544ac86ca",
 "deploy/closed_portal_owner_off/sales_legacy_history.py": "5014a5fd36d0b64beb121fc4964bcddee9823d38"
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
    need(base==BASE_TAG)
    return ("FROM "+base+"\nCOPY payload/ /app/\n"
       'LABEL org.wokker.private-owner-sales-overlay="'+REV+'"\n'
       "ENTRYPOINT "+json.dumps(ENTRY,separators=(",",":"))+"\nCMD []\n").encode()

def stage_context(ctx,files):
    for path,data in files.items():
        f=ctx/path;f.parent.mkdir(parents=True,exist_ok=True)
        with f.open("xb") as w:w.write(data)
        # Public code in a root-private build context; Docker COPY preserves
        # mode bits. Ensure explicit runtime UID can read and traverse all
        # reviewed old/new overlays (without granting a writable rootfs).
        os.chmod(f,0o644)
        for p in f.parents:
            if p==ctx:break
            os.chmod(p,0o755)

def main():
    a=argparse.ArgumentParser(description="Build fixed inert private owner + Sales overlay; never start")
    a.add_argument("--source-git",required=True)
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
    before=command(dock+["ps","-a","--no-trunc","--format","{{.ID}}|{{.Image}}|{{.State}}|{{.Names}}"],env)
    b=image(dock,BASE_TAG,env)
    need(b["Id"]==v.expected_base_id and b.get("Os")=="linux" and b.get("Architecture")=="amd64")
    need(not b["Config"].get("ExposedPorts") and not b["Config"].get("Volumes")
         and b["Config"].get("Entrypoint")==ENTRY and not b["Config"].get("Cmd")
         and b["Config"].get("Labels",{}).get("org.wokker.private-owner-overlay")==BASE_REV)
    need(image(dock,NEW_TAG,env,allow_missing=True) is None)
    files=source(checkout,env)
    payload=ctx/"payload";payload.mkdir(mode=0o755);os.chmod(payload,0o755)
    # Copy nested directory entries as well as file modes, not only the
    # contents of a potentially existing root-only inherited directory.
    stage_context(payload,files)
    df=dockerfile(BASE_TAG)
    with (ctx/"Dockerfile").open("xb") as f:f.write(df)
    command(dock+["build","--network","none","--pull=false","--platform","linux/amd64","--force-rm","-t",NEW_TAG,str(ctx)],
      env,timeout=180)
    after=command(dock+["ps","-a","--no-trunc","--format","{{.ID}}|{{.Image}}|{{.State}}|{{.Names}}"],env)
    result=image(dock,NEW_TAG,env)
    need(before==after and image(dock,BASE_TAG,env)["Id"]==v.expected_base_id)
    need(result.get("Os")=="linux" and result.get("Architecture")=="amd64")
    c=result["Config"]
    need(c.get("Entrypoint")==ENTRY and not c.get("Cmd") and not c.get("ExposedPorts") and not c.get("Volumes")
         and c.get("Labels",{}).get("org.wokker.private-owner-overlay")==BASE_REV
         and c.get("Labels",{}).get("org.wokker.private-owner-sales-overlay")==REV
         and c.get("User")==b["Config"].get("User") and c.get("WorkingDir")==b["Config"].get("WorkingDir"))
    receipt=dict(format="PRIVATE_OWNER_SALES_OVERLAY_BUILD_ONLY_V1",source_revision=REV,base_tag=BASE_TAG,
         base_config_id=v.expected_base_id,tag=NEW_TAG,local_config_id=result["Id"],dockerfile_sha256=sha(df),
         source_file_sha256={k:sha(x) for k,x in files.items()},source_blob_pins=PINS,
         containers_unchanged=True,public_ingress=False,runtime_started=False,historical_peer_enabled=False,publication_allowed=False,activation="HOLD")
    with (out/"overlay-receipt.json").open("x",encoding="utf-8") as f:
        json.dump(receipt,f,sort_keys=True,separators=(",",":"));f.write("\n");f.flush();os.fsync(f.fileno())
    print("PRIVATE_OWNER_SALES_OVERLAY_BUILD_ONLY_INERT_ENTRY_OK")
    print("PRIVATE_OWNER_SALES_OVERLAY_RECEIPT",sha((out/"overlay-receipt.json").read_bytes()))
    print("HOLD_RUNTIME_ROLE_PEER_APPROVAL_AND_COMBINED_NATIVE_SMOKE")
    return 78
if __name__=="__main__":
    try:raise SystemExit(main())
    except (Hold,OSError,ValueError,TypeError,KeyError,sp.SubprocessError):
        print("HOLD_PRIVATE_OWNER_SALES_OVERLAY_BUILD_REVIEW")
        raise SystemExit(78)
