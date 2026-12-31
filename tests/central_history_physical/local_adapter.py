"""Only transport adapters for the already tested #958 synthetic fixture."""
from pathlib import Path
import base64
import json
import os
import re
import secrets
import socket
import subprocess as sp

BOUND=None


def enabled():
    return (BOUND is not None and os.geteuid()==0
        and {n for _,n in socket.if_nameindex()}=={"lo"}
        and os.readlink("/proc/self/ns/net")!=os.readlink("/proc/1/ns/net"))


def bind(image,pg,config):
    global BOUND
    if BOUND is not None or not all(re.fullmatch(r"sha256:[a-f0-9]{64}",v) for v in (image,pg)):
        raise ValueError("fixture binding")
    BOUND=(image,pg,str(config))
    if not enabled():
        BOUND=None
        raise ValueError("fixture namespace")


def docker_argv():
    if not enabled():
        raise ValueError("OFF")
    return ["docker","--config",BOUND[2],"--host=unix:///var/run/docker.sock"]


def pg_image():
    if not enabled():
        raise ValueError("OFF")
    return BOUND[1]


def run_python(args,data=None):
    if not enabled():
        raise ValueError("OFF")
    docker=docker_argv()
    image=BOUND[0]
    name="wokker-archive-parser-"+secrets.token_hex(8)
    def cmd(*a,**kw):
        return sp.run(docker+list(a),stdout=sp.PIPE,check=True,timeout=90,**kw).stdout
    ident=cmd("create","--name",name,"-i","--pull=never","--network=none","--read-only",
      "--cap-drop=ALL","--security-opt=no-new-privileges","--pids-limit=64","--memory=512m","--memory-swap=512m",
      "--cpus=1","--user","10003:11002","--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
      "-e","DATABASE_URL=postgresql://fixture@127.0.0.1:1/unreachable",
      "-e","ADMIN_PASSWORD=fixture-only","--entrypoint","python",image,*args).decode().strip()
    try:
        row,=json.loads(cmd("inspect",ident));h=row["HostConfig"]
        if (row["Id"]!=ident or row["Image"]!=image or row["Config"]["User"]!="10003:11002"
                or h["NetworkMode"]!="none" or h["PortBindings"] or h["Privileged"] or h["Binds"]
                or not h["ReadonlyRootfs"] or "ALL" not in h["CapDrop"] or h["CapAdd"]
                or any(m["Type"]!="tmpfs" for m in row["Mounts"])):
            raise ValueError("unsafe fixture container")
        return cmd("start","-a","-i",ident,input=data or b"")
    finally:
        cmd("rm","-f","-v",ident)


def book(a=120.25,b=-20.15):
    # Only the two exact generated test workbooks from #965; no filename input.
    if (a,b) not in ((120.25,-20.15),(121.25,-21.15)):
        raise ValueError("fixture book scope")
    code=("import sys; sys.path.insert(0,'/lab/deploy/sales_history_pilot_off/legacy_review'); "
          "from synthetic_test import book; sys.stdout.buffer.write(book("+repr(a)+","+repr(b)+"))")
    raw=run_python(["-c",code])
    if not 0<len(raw)<1024**2:
        raise ValueError("fixture workbook size")
    return raw


def parse(data,sha,evidence,plan):
    # Identical private envelope consumed by #958's unchanged parser_child.
    # Only its transport changes: a verified, disconnected Python3.11 image.
    blob=json.dumps(dict(parent_netns=os.stat("/proc/self/ns/net").st_ino,
        workbook=base64.b64encode(data).decode(),expected_sha=sha,evidence=evidence,
        name=plan["approved_name"],source_label=plan.get("source_label",plan["approved_name"]),
        day=plan["approved_day"])).encode()
    if len(blob)>15*1024**2:
        raise ValueError("fixture envelope size")
    raw=run_python(["/lab/deploy/sales_history_pilot_off/legacy_review/local_runner.py","--internal-parser"],blob)
    if raw.strip()!=b"HISTORICAL_FILE_GROUP_MATCH_ONLY":
        raise ValueError("fixture file proof HOLD")
    return "HISTORICAL_FILE_GROUP_MATCH_ONLY"
