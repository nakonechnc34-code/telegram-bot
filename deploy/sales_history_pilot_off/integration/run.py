"""Only a temporary isolated synthetic stack. CI, not a server installer."""
from pathlib import Path
import tempfile
import subprocess as sp
import secrets
import os
import time
import json
import sys
import shutil

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
PG="postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57"


def main():
    if sys.argv[1:]!=["--synthetic"] or os.getenv("DOCKER_CONTEXT") or os.getenv("DOCKER_HOST","unix:///var/run/docker.sock")!="unix:///var/run/docker.sock":
        raise SystemExit("OFF")
    prefix="wokker-history-fixture-"+secrets.token_hex(8)
    db=prefix+"-pg"; reader=prefix+"-reader"; image=prefix+":run"
    pgvol=prefix+"-pgsock"; ipc=prefix+"-ipc"
    docker=["docker","--host=unix:///var/run/docker.sock"]
    def cmd(*args, **kw):
        return sp.run([*docker,*args],check=True,stdout=sp.PIPE,**kw).stdout
    roles={"seed":"10004:11002","reader":"10002:11002","portal":"10003:11002","peer":"10005:11002"}
    def app(action,*,detached=False):
        args=["run","--network=none","--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",
              "--pids-limit=64","--memory=768m","--cpus=1","--user",roles[action],
              "--tmpfs=/tmp:rw,noexec,nosuid,size=32m","-e","WOKKER_HISTORY_FIXTURE=1"]
        for key in allowed[action]:
            args+=["-v",str(keys/key)+":/keys/"+key+":ro"]
        if action!="peer":
            args+=["-v",pgvol+":/var/run/postgresql:ro"]
        if action!="seed":
            args+=["-v",ipc+":/reader"+("" if action=="reader" else ":ro")]
        args+=["--name",prefix+"-"+action,"-d"] if detached else ["--rm"]
        return cmd(*args,image,action)
    keyhome=tempfile.TemporaryDirectory(prefix=prefix+"-keys-")
    keys=Path(keyhome.name)
    values={name:secrets.token_hex(32) for name in ("admin","export","reader","auth","session")}
    for name,value in values.items():
        p=keys/name;p.write_text(value);p.chmod(0o444)
    allowed={"seed":("admin","export","session"),"reader":("reader",),"portal":("auth","session"),"peer":()}
    try:
        # git archive restricts the context to tracked files at the checked-out
        # exact commit. No .env, Git config, host file paths or credentials.
        with tempfile.TemporaryDirectory() as work:
            stage=Path(work)
            paths=["requirements.txt","config.py","db.py","routes","utils","middleware","scripts","deploy/sales_history_pilot_off"]
            archive=sp.check_output(["git","-C",str(ROOT),"archive","HEAD",*paths])
            sp.run(["tar","-xf","-","-C",work],input=archive,check=True)
            shutil.copyfile(stage/"deploy/sales_history_pilot_off/integration/Dockerfile",stage/"Dockerfile")
            cmd("build","-q","-t",image,work)
        cmd("volume","create",pgvol)
        cmd("volume","create",ipc)
        cmd("run","-d","--name",db,"--network=none","--memory=1g","--cpus=1.5","--pids-limit=128",
            "--security-opt=no-new-privileges","-v",pgvol+":/var/run/postgresql",
            "-e","POSTGRES_USER=fixture_admin","-e","POSTGRES_PASSWORD_FILE=/keys/admin",
            "-v",str(keys/"admin")+":/keys/admin:ro",
            "-e","POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=reject",
            PG,"postgres","-c","listen_addresses=","-c","unix_socket_directories=/var/run/postgresql")
        def psql(*args, **kw):
            return cmd("exec","-i",db,"sh","-ec",
                'export PGPASSWORD="$(cat /keys/admin)"; exec psql -Xqv ON_ERROR_STOP=1 -U fixture_admin -d postgres "$@"',"db",*args,**kw)
        for _ in range(60):
            try:
                cmd("exec",db,"sh","-ec","test $(head -1 /var/lib/postgresql/data/postmaster.pid)=1 && pg_isready -q")
                # postgres 17's temporary initdb server also has a pid; only
                # use the finalized server running as container PID 1.
                if cmd("exec",db,"sh","-ec","head -1 /var/lib/postgresql/data/postmaster.pid").strip()==b"1":
                    break
            except sp.CalledProcessError:
                time.sleep(1)
        else:
            raise RuntimeError("PG fixture not ready")
        # SQL only inside synthetic named container.
        schema=(HERE/"seed.sql").read_text()
        for name in ("export","reader","auth"):
            schema=schema.replace("__"+name.upper()+"_KEY__",values[name])
        psql(input=schema.encode())
        print(app("seed").decode(),end="")
        app("reader",detached=True)
        for _ in range(30):
            logs=cmd("logs",reader)
            if b"PRIVATE_READER_READY" in logs:
                break
            time.sleep(1)
        else:
            raise RuntimeError("private reader not ready")
        print(app("peer").decode(),end="")
        print(app("portal").decode(),end="")
        logs=cmd("logs",reader)
        assert logs.count(b"PRIVATE_READER_CALL")==2
        for cid in (db,reader):
            cfg=json.loads(cmd("inspect",cid))[0]["HostConfig"]
            assert cfg["NetworkMode"]=="none" and not cfg["PortBindings"] and not cfg["Privileged"]
        print("INTEGRATED_OFF_OK 2 qualified reads; all other requests rejected",flush=True)
    finally:
        for name in (reader,db):
            sp.run([*docker,"logs",name],check=False)
            sp.run([*docker,"rm","-f","-v",name],check=False,stdout=sp.DEVNULL)
        for v in (pgvol,ipc):
            sp.run([*docker,"volume","rm",v],check=False,stdout=sp.DEVNULL)
        sp.run([*docker,"image","rm",image],check=False,stdout=sp.DEVNULL)
        keyhome.cleanup()


if __name__=="__main__":
    main()
