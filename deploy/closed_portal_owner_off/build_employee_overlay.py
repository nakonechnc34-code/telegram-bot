#!/usr/bin/env python3
"""Build inert employee overlay only from reviewed public source pins."""
import argparse,hashlib,json,os,re,stat,subprocess
from pathlib import Path
BASE_REV="fe1731701356f765082d8f5a2d7401c6d74bf0ab"
SOURCE="9be3d15a08e1ec8b060dea4a5e7b06d691ab5409"
BASE_TAG="wokker-private-owner-sales-exclusive-off/runtime:"+BASE_REV
TAG="wokker-private-employee-off/runtime:"+SOURCE
FILES={"routes/portal_pilot.py":"dae82eb1aec2e746d64a5fad5c80ce273ffe88ce","routes/portal_session.py":"45e59e61e0b6f602169043449d5d042b2612b739",
       "utils/native_employee_pilot.py":"13f17b4e361abbac2cc028a33fb6d2c17f01b1a3","routes/portal_holiday.py":"0b5ed3fd070385ecbe5e545128a8d1802e006daf",
       "deploy/closed_portal_owner_off/private_employee_launcher.py":"396e9e4722525825573a48397873daf420cf6115"}
def need(ok):
    if not ok:raise RuntimeError("HOLD")
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(b):return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()
def raw(path,mode=0o600):
    q=Path(path);s=q.lstat()
    need(q.is_absolute() and q.resolve()==q and stat.S_ISREG(s.st_mode) and s.st_uid==0
        and stat.S_IMODE(s.st_mode)==mode and s.st_nlink==1 and 0<s.st_size<2_000_000)
    return q.read_bytes()
def cmd(args,t=120):
    p=subprocess.run(["/usr/bin/docker","--host","unix:///var/run/docker.sock"]+args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=t,
      env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C","DOCKER_BUILDKIT":"0"})
    need(p.returncode==0);return p.stdout.decode().strip()
def image(tag):
    a=json.loads(cmd(["image","inspect",tag]));need(type(a)is list and len(a)==1);return a[0]
def write(q,b,mode):
    fd=os.open(q,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,"wb") as f:os.fchmod(f.fileno(),mode);f.write(b);f.flush();os.fsync(f.fileno())
def main():
    need(os.geteuid()==0);os.umask(0o077)
    a=argparse.ArgumentParser()
    for n in ("base-receipt","source-dir","output-dir"):a.add_argument("--"+n,required=True)
    v=a.parse_args();d=Path(v.output_dir);s=d.lstat()
    need(d.is_absolute() and d.resolve()==d and stat.S_ISDIR(s.st_mode) and s.st_uid==0 and stat.S_IMODE(s.st_mode)==0o700 and not list(d.iterdir()))
    b=raw(v.base_receipt);base=json.loads(b);i=image(BASE_TAG)
    need(base["format"]=="PRIVATE_OWNER_SALES_EXCLUSIVE_ROUTE_PATCH_V1" and base["source_revision"]==BASE_REV
       and base["tag"]==BASE_TAG and base["local_config_id"]==i["Id"]
       and base["runtime_started"] is base["public_ingress"] is False and base["activation"]=="HOLD"
       and not i["Config"].get("Volumes") and not i["Config"].get("ExposedPorts"))
    before=cmd(["ps","-aq","--no-trunc"])
    ctx=d/"context";ctx.mkdir(mode=0o700)
    hashes={};lines=["FROM "+BASE_TAG,"LABEL org.wokker.private-employee-overlay="+SOURCE]
    src=Path(v.source_dir)
    for name,pin in FILES.items():
        data=raw(src/name);need(blob(data)==pin)
        copy=ctx/name;copy.parent.mkdir(parents=True,exist_ok=True)
        write(copy,data,0o644);hashes[name]=sha(data)
        lines.append("COPY "+name+" /app/"+name)
    lines+=['USER 19002:19002','ENTRYPOINT ["python","-I","-B","/app/deploy/closed_portal_owner_off/private_employee_launcher.py"]','CMD []']
    dockerfile=("\n".join(lines)+"\n").encode();write(ctx/"Dockerfile",dockerfile,0o644)
    cmd(["build","--network","none","--pull=false","-t",TAG,str(ctx)],180)
    j=image(TAG);need(j["Config"]["User"]=="19002:19002" and j["Config"]["Entrypoint"]==["python","-I","-B","/app/deploy/closed_portal_owner_off/private_employee_launcher.py"]
        and not j["Config"].get("Volumes") and not j["Config"].get("ExposedPorts")
        and j["Config"].get("Labels",{}).get("org.wokker.private-employee-overlay")==SOURCE)
    code="import hashlib,pathlib; a="+repr(hashes)+"; assert all(hashlib.sha256((pathlib.Path('/app')/p).read_bytes()).hexdigest()==v for p,v in a.items()); print('EMPLOYEE_SOURCE_READABLE')"
    need(cmd(["run","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true","--user","19002:19002","--entrypoint","python",j["Id"],"-I","-B","-c",code])=="EMPLOYEE_SOURCE_READABLE")
    need(cmd(["ps","-aq","--no-trunc"])==before)
    # Default entrypoint is deliberately non-runnable; test without a DB mount.
    inert=subprocess.run(["/usr/bin/docker","--host","unix:///var/run/docker.sock","run","--rm","--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges=true",j["Id"]],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,env={"PATH":"/usr/bin:/usr/sbin:/bin","LANG":"C"})
    need(inert.returncode==78 and inert.stdout.strip()==b"HOLD_EMPLOYEE_RUNTIME_ROLE_PEER_AND_PRIVATE_INGRESS" and cmd(["ps","-aq","--no-trunc"])==before)
    receipt={"format":"PRIVATE_EMPLOYEE_OVERLAY_BUILD_ONLY_V1","source_revision":SOURCE,"base_receipt_sha256":sha(b),"base_config_id":i["Id"],"tag":TAG,"local_config_id":j["Id"],
      "dockerfile_sha256":sha(dockerfile),"source_blob_pins":FILES,"source_file_sha256":hashes,"runtime_started":False,"public_ingress":False,"activation":"HOLD"}
    q=json.dumps(receipt,sort_keys=True,separators=(",",":")).encode()
    write(d/"overlay-receipt.json",q,0o600);print("PRIVATE_EMPLOYEE_OVERLAY_BUILD_ONLY_OK",sha(q))
if __name__=="__main__":
    try:main()
    except Exception:print("HOLD_PRIVATE_EMPLOYEE_OVERLAY");raise SystemExit(78) from None
