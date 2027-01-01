"""Build the full notification source overlay atop an attested, local OFF portal.
No runtime start, provider, external network, database connections or secret reads.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PORTAL_RECIPE = "38c948db987a217212dbea432061dd9a2f980855"
APP_SOURCE = "4aa7e94b119d3fe9bdafcd80822838a56b9d48f3"
OVERLAY_SOURCE = "84067ca56c135da233629f075edf22d6c6b1d5f5"
BASE = "wokker-portal-staged-off:" + PORTAL_RECIPE[:12]
TAG = "wokker-notifications-staged-off:" + OVERLAY_SOURCE[:12]
BASE_CONFIG = "sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666"
PINS = {
    "scripts/review_alert_worker.py": "338d4ad0262213e543e9e9964b8a769ae48c2d42",
    "scripts/ratings_schedule_worker.py": "38c898f9be25a8e5e9c433af382c5929b990453a",
    "scripts/stoplists_worker.py": "7ea83f83eeda3a4bbf1361458fa51e0fd7e7141c",
    "utils/review_alert_runtime.py": "0dec178245aca5ad1e8e90001f232fa6cd3115a2",
    "utils/ratings_schedule_runtime.py": "8f55c651d1c7ce942c7700ec93f5411cf12c18df",
    "utils/vendor_review_worker.py": "640242372487e21ccd491776a13c9b80a2df6f7d",
    "utils/yandex_db.py": "e89c82e4a333154950b911b0f75189fbdb9d4a3e",
    "routes/yandex_ratings.py": "5bee8f392371ca97bee18d192fb1a22a643cac6a"
}
ENV = {"PATH":"/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL":"C","DOCKER_BUILDKIT":"0"}
HEX = re.compile(r"[0-9a-f]{64}")
OFF = {
    "WOKKER_VENDOR_WORKER_MODE":"off", "WOKKER_VENDOR_PERIODIC_AUTO_PREPARE":"0",
    "WOKKER_REVIEW_ALERT_WORKER_MODE":"off","WOKKER_VENDOR_REVIEW_WORKER":"0",
    "WOKKER_RATINGS_SCHEDULE_WORKER_MODE":"off","WOKKER_YANDEX_RATINGS_WORKER":"0",
    "WOKKER_STOPLIST_WORKER_MODE":"off","PYTHON_DOTENV_DISABLED":"1",
}

def need(ok):
    if not ok:
        raise ValueError("HOLD")

def digest(b):
    return hashlib.sha256(b).hexdigest()

def private_file(p):
    p = Path(p)
    need(p.is_absolute() and p.resolve()==p and p.is_file())
    st = p.stat()
    need(st.st_uid==0 and not stat.S_IMODE(st.st_mode)&0o077)
    need(st.st_size <= 16*1024*1024)
    return p.read_bytes()

def receipt(raw, pin):
    need(HEX.fullmatch(pin) and digest(raw)==pin)
    r = json.loads(raw)
    need(r["format"]=="PORTAL_IMAGE_BUILT_OFF_NOT_STARTED"
         and r["recipe_revision"]==PORTAL_RECIPE and r["app_source"]==APP_SOURCE
         and r["tag"]==BASE and r["base_config_id"]==BASE_CONFIG
         and re.fullmatch(r"sha256:[0-9a-f]{64}",r["local_config_id"])
         and HEX.fullmatch(r["source_receipt_sha256"]) and HEX.fullmatch(r["wheel_review_sha256"]))
    need(all(r[k] is True for k in ("no_runtime_started","no_database_access","no_external_calls","no_public_ingress")))
    return r

def files(root=HERE/"overlay"):
    result={}
    for path, want in PINS.items():
        p=root/path
        need(p.is_file() and p.resolve()==p.absolute() and p.stat().st_size<=1024*1024)
        b=p.read_bytes()
        need(hashlib.sha1(b"blob "+str(len(b)).encode()+b"\x00"+b).hexdigest()==want)
        compile(b, path, "exec")
        result[path]=b
    return result

def validate_base(row,r):
    c=row["Config"]
    labels=c["Labels"]
    need(row["Id"]==r["local_config_id"] and BASE in row["RepoTags"])
    need(labels["org.wokker.mode"]=="OFF_BUILD_ONLY"
         and labels["org.wokker.app-source"]==APP_SOURCE
         and labels["org.wokker.recipe"]==PORTAL_RECIPE
         and labels["org.wokker.source-receipt"]==r["source_receipt_sha256"]
         and labels["org.wokker.wheel-review"]==r["wheel_review_sha256"])
    need(c["User"]=="10003:11003" and c["Entrypoint"]==["python","-I","-B","/opt/portal-off/guard.py"]
         and c["Cmd"]==["--off"] and not c.get("ExposedPorts") and not c.get("Volumes"))
    return row["Id"]

def validate_candidate(row,r):
    c=row["Config"]
    labels=c["Labels"]
    need(TAG in row["RepoTags"] and re.fullmatch(r"sha256:[0-9a-f]{64}",row["Id"])
         and labels["org.wokker.notifications-source"]==OVERLAY_SOURCE
         and labels["org.wokker.notifications-mode"]=="OFF_BUILD_ONLY"
         and labels["org.wokker.notifications-base"]==r["local_config_id"])
    need(labels["org.wokker.app-source"]==APP_SOURCE and labels["org.wokker.recipe"]==PORTAL_RECIPE
         and labels["org.wokker.wheel-review"]==r["wheel_review_sha256"]
         and c["User"]=="10003:11003" and not c.get("ExposedPorts") and not c.get("Volumes")
         and c["Entrypoint"]==["python","-I","-B","/opt/notifications-off/guard.py"] and c["Cmd"]==["--off"])
    e=dict(v.split("=",1) for v in c["Env"])
    need(all(e.get(k)==v for k,v in OFF.items()))
    return row["Id"]

def put(p,b):
    p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with p.open("xb") as f:
        f.write(b)
    p.chmod(0o600)

def docker(cli,*args,quiet=False,check=True):
    return subprocess.run(["docker","--config",str(cli),"--host=unix:///var/run/docker.sock",*map(str,args)],
        env=ENV,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL if quiet else subprocess.PIPE,
        stderr=subprocess.DEVNULL,timeout=900,check=check)

def build(receipt_path,pin,out):
    need(os.geteuid()==0)
    r=receipt(private_file(receipt_path),pin)
    source=files()
    out=Path(out)
    need(out.is_absolute() and not out.exists() and out.parent.resolve()==out.parent
         and out.parent.stat().st_uid==0 and not stat.S_IMODE(out.parent.stat().st_mode)&0o077
         and shutil.disk_usage(out.parent).free>=2*1024**3)
    out.mkdir(mode=0o700)
    cli=out/"cli"
    cli.mkdir(mode=0o700)
    before=docker(cli,"ps","-aq").stdout
    base,=json.loads(docker(cli,"image","inspect",BASE).stdout)
    validate_base(base,r)
    need(docker(cli,"image","inspect",TAG,quiet=True,check=False).returncode!=0)
    ctx=out/"context"
    ctx.mkdir(mode=0o700)
    for n,b in source.items():
        put(ctx/"overlay"/n,b)
    for n in ("guard.py","Dockerfile"):
        put(ctx/n,(HERE/n).read_bytes())
    docker(cli,"build","--network","none","--pull=false","--rm","--force-rm",
        "--label","org.wokker.notifications-source="+OVERLAY_SOURCE,
        "--label","org.wokker.notifications-mode=OFF_BUILD_ONLY",
        "--label","org.wokker.notifications-base="+r["local_config_id"],
        "-t",TAG,ctx,quiet=True)
    after,=json.loads(docker(cli,"image","inspect",BASE).stdout)
    validate_base(after,r)
    row,=json.loads(docker(cli,"image","inspect",TAG).stdout)
    iid=validate_candidate(row,r)
    need(docker(cli,"ps","-aq").stdout==before)
    build_receipt={"format":"NOTIFICATIONS_IMAGE_BUILT_OFF_NOT_STARTED","tag":TAG,"local_config_id":iid,
        "app_source":APP_SOURCE,"overlay_source":OVERLAY_SOURCE,"portal_receipt_sha256":pin,
        "portal_local_config_id":r["local_config_id"],"files_sha256":{n:digest(b) for n,b in source.items()},
        "no_runtime_started":True,"no_database_access":True,"no_external_calls":True,"no_public_ingress":True}
    b=(json.dumps(build_receipt,sort_keys=True,separators=(",",":"))+"\n").encode()
    put(out/"build-receipt.json",b)
    print("NOTIFICATIONS_FULL_SOURCE_IMAGE_BUILT_OFF_NO_START",digest(b))

if __name__=="__main__":
    os.umask(0o077)
    try:
        if sys.argv[1:]==["--check-overlay"]:
            files()
            print("NOTIFICATIONS_EXACT_8_RUNTIME_FILES_OFF")
        elif len(sys.argv)==5 and sys.argv[1]=="--build-only":
            build(*sys.argv[2:])
        else:
            raise ValueError("HOLD")
    except BaseException:
        print("NOTIFICATIONS_STAGING_HOLD_NO_START",flush=True)
        raise SystemExit(78) from None
