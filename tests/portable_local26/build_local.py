"""Connected build of exact public fixture sources; no portable tar/OCI claims."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess as sp
import sys
import tempfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/"tests/portable_off"))
from build import build,audit,compose,ROLES,tag,require,run
sys.path.insert(0,str(ROOT/"tests/portable_compat26"))
from offline26 import toolchain


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def inspect(role,revision):
    name=tag(role,revision)
    info,=json.loads(run("docker","image","inspect",name))
    labels=info["Config"]["Labels"]
    require(info["Os"]=="linux" and info["Architecture"]=="amd64"
            and labels["org.opencontainers.image.revision"]==revision and labels["wokker.off"]==role,
            "wrong local image")
    require(info["Id"].startswith("sha256:") and len(info["Id"])==71,"unknown config ID")
    if role=="db":
        require("PG_MAJOR=17" in info["Config"]["Env"],"wrong DB image")
    return dict(mode="local-build",role=role,revision=revision,tag=name,id=info["Id"])


def main():
    if len(sys.argv)!=4 or sys.argv[1]!="--build-local":
        raise SystemExit("OFF")
    revision=sys.argv[2];out=Path(sys.argv[3]).resolve()
    os.umask(0o077)
    require(not os.getenv("DOCKER_CONTEXT") and os.getenv("DOCKER_HOST","unix:///var/run/docker.sock")=="unix:///var/run/docker.sock","local Docker only")
    toolchain()
    out.mkdir(mode=0o700)
    # No inherited registry credentials, real provider credentials, .env or
    # alternate daemon. Build connects only for public image/dependency/audit.
    client=out/"client";client.mkdir(mode=0o700)
    path=os.environ.get("PATH","/usr/local/bin:"+os.defpath)
    os.environ.clear()
    os.environ.update(PATH=path,HOME=str(out),DOCKER_HOST="unix:///var/run/docker.sock",
        DOCKER_CONFIG=str(client),DOCKER_BUILDKIT="1",GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0="safe.directory",GIT_CONFIG_VALUE_0=str(ROOT),GIT_OPTIONAL_LOCKS="0")
    require(run("git","-C",ROOT,"rev-parse","HEAD").decode().strip()==revision
        and not run("git","-C",ROOT,"status","--porcelain","--untracked-files=no"),"exact clean revision required")
    require(run(sys.executable,"-I",ROOT/"deploy/sales_pilot_off/candidate.py","--verify-off").strip()==b"PINNED_SOURCE_OK; STAGING_HOLD","source lock failed")
    with tempfile.TemporaryDirectory() as context:
        build(Path(context),revision)
    audit(tag("portal",revision),out)
    copies={"offline.py":ROOT/"tests/portable_off/offline.py",
            "offline26.py":ROOT/"tests/portable_compat26/offline26.py",
            "local_run.py":HERE/"local_run.py"}
    for name,p in copies.items():shutil.copyfile(p,out/name)
    (out/"compose.json").write_text(json.dumps(compose(),indent=2,sort_keys=True)+"\n")
    meta=dict(mode="local-build",commit=revision,platform="linux/amd64",
        built_at=datetime.now(timezone.utc).isoformat(),
        images={role:inspect(role,revision) for role in ROLES},
        files={name:sha(out/name) for name in (*copies,"compose.json","audit.json","packages.txt")})
    receipt=out/"local-receipt.json"
    receipt.write_text(json.dumps(meta,sort_keys=True,indent=2)+"\n")
    print("LOCAL_BUILD_RECEIPT",revision,sha(receipt),flush=True)


if __name__=="__main__":
    main()
