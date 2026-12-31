"""CI-only synthetic PG17+HTTPS contract; no actual-data parameters or VPS installer."""
from pathlib import Path
import importlib.util
import json
import os
import secrets
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
spec=importlib.util.spec_from_file_location("locked_public_inputs",REPO/"tests/central_entry_source26/entry.py")
public=importlib.util.module_from_spec(spec); spec.loader.exec_module(public)


def main():
    if (sys.argv[1:]!=["--synthetic-ci"] or not __debug__
        or os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("RUNNER_ENVIRONMENT")!="github-hosted"
        or os.getenv("DOCKER_CONTEXT") or os.getenv("DOCKER_HOST")):
        raise SystemExit("OFF")
    run_fixture()


def run_fixture(prepared_image=None,prepared_pg=None):
    """Same synthetic lifecycle; the separate physical launcher verifies IDs first."""
    if (prepared_image is None)!=(prepared_pg is None):
        raise SystemExit("HOLD incomplete image binding")
    if prepared_image is not None:
        import re
        import socket
        if (os.geteuid()!=0 or not re.fullmatch(r"sha256:[a-f0-9]{64}",prepared_image)
                or not re.fullmatch(r"sha256:[a-f0-9]{64}",prepared_pg)
                or {n for _,n in socket.if_nameindex()}!={"lo"}
                or os.readlink("/proc/self/ns/net")==os.readlink("/proc/1/ns/net")):
            raise SystemExit("HOLD prepared local fixture")
    prefix="wokker-archive-lab-"+secrets.token_hex(8)
    db,portal,reader=prefix+"-db",prefix+"-portal",prefix+"-reader"
    pgvol,ipc=prefix+"-pg",prefix+"-ipc"
    image=prepared_image or prefix+":run"
    created=[]; volumes=[]
    with tempfile.TemporaryDirectory(prefix=prefix+"-") as work:
        work=Path(work)
        cfg=work/"docker";cfg.mkdir()
        docker=["docker","--config",str(cfg),"--host=unix:///var/run/docker.sock"]
        env=public.ENV.copy()
        env["DOCKER_BUILDKIT"]="0" if prepared_image is not None else "1"
        def cmd(*a,**kw):
            return sp.run(docker+list(a),env=env,check=True,stdout=sp.PIPE,timeout=150,**kw).stdout
        def exact(ident,network="none"):
            row,=json.loads(cmd("inspect",ident))
            h=row["HostConfig"]
            assert row["Id"]==ident and h["NetworkMode"]==network and not h["PortBindings"] and not h["Privileged"]
            return row
        def ready_logs(ident,marker,count=1):
            if not exact(ident)["State"]["Running"]:
                cmd("logs",ident).decode()
                raise RuntimeError("fixture container stopped")
            return cmd("logs",ident).count(marker)==count
        def wait(predicate):
            for _ in range(60):
                try:
                    if predicate():
                        return
                except sp.CalledProcessError:
                    pass
                time.sleep(1)
            raise RuntimeError("fixture readiness HOLD")
        keys=work/"keys";keys.mkdir()
        values={k:secrets.token_hex(32) for k in ("admin","auth","reader","session","login")}
        for k,v in values.items():
            f=keys/k;f.write_text(v);f.chmod(0o444)
        sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                "-subj","/CN=wokkeruser.ru","-addext","subjectAltName=DNS:wokkeruser.ru",
                "-keyout",keys/"tls.key","-out",keys/"tls.crt"],check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        (keys/"tls.crt").chmod(0o444); (keys/"tls.key").chmod(0o444)
        def app(action,name,args=(),detach=False):
            u={"seed":"10004","reader":"10002","portal":"10003","peer":"10005"}[action]
            keyset={"seed":("admin","auth","reader","login"),"reader":("reader",),
                    "portal":("auth","session","tls.crt","tls.key"),"peer":()}[action]
            options=["run","--name",name,"--pull=never","--network=none","--read-only","--cap-drop=ALL",
                     "--security-opt=no-new-privileges","--pids-limit=64","--memory=512m","--memory-swap=512m",
                     "--cpus=1","--user",u+":11002","--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
                     "-e","CENTRAL_ARCHIVE_FIXTURE=1"]
            for k in keyset:
                options += ["-v",str(keys/k)+":/keys/"+k+":ro"]
            if action!="peer":
                options += ["-v",pgvol+":/var/run/postgresql:ro"]
            if action!="seed":
                options += ["-v",ipc+":/reader"+("" if action=="reader" else ":ro")]
            if detach:
                ident=cmd(*options,"-d",image,action,*args).decode().strip()
                created.append(ident); exact(ident)
                return ident
            # One ephemeral container with random name; verify before start.
            options[0]="create"
            ident=cmd(*options,image,action,*args).decode().strip()
            created.append(ident);exact(ident)
            print(cmd("start","-a",ident).decode(),end="")
            assert json.loads(cmd("inspect",ident))[0]["State"]["ExitCode"]==0
        def check(mode):
            print(cmd("exec","-i","--user","10003:11002",portal,"python",
                      "/lab/tests/central_history_off/exercise.py","check",mode,
                      input=(values["login"]+"\n").encode()).decode(),end="")
        def sql(database,statement):
            return cmd("exec","-i",db,"sh","-ec",
                       'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d "$1" -c "$2"',
                       "lab",database,statement).decode().strip()
        try:
            if prepared_image is None:
                # No broad requirements install; reuse #963's exact minimal public wheels.
                ctx=work/"ctx";ctx.mkdir();(ctx/"wheels").mkdir(); (ctx/"app").mkdir()
                (ctx/"locked-requirements.txt").write_text(public.wheelset(ctx/"wheels",True))
                paths=["config.py","db.py","routes","utils","middleware","scripts","deploy/central_entry_off",
                       "deploy/sales_history_pilot_off/policy.py","deploy/sales_history_pilot_off/attest.sql",
                       "tests/central_history_off"]
                archive=sp.check_output(["git","-C",str(REPO),"archive","HEAD",*paths],env=env)
                sp.run(["tar","-xf","-","-C",ctx/"app"],input=archive,check=True)
                shutil.copyfile(HERE/"Dockerfile",ctx/"Dockerfile")
                for role,(ref,ident) in public.BASES.items():
                    cmd("pull","--platform=linux/amd64",ref)
                    assert json.loads(cmd("image","inspect",ref))[0]["Id"]==ident
                cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",image,str(ctx))
            for v in (pgvol,ipc):
                cmd("volume","create",v);volumes.append(v)
            pgimg=prepared_pg or public.BASES["postgres"][0]
            ident=cmd("run","-d","--name",db,"--pull=never","--network=none","--pids-limit=128","--cpus=1.5",
                "--memory=1g","--memory-swap=1g","--security-opt=no-new-privileges",
                "--tmpfs=/var/lib/postgresql/data:rw,nosuid,nodev,size=512m",
                "-v",pgvol+":/var/run/postgresql","-v",str(keys/"admin")+":/keys/admin:ro",
                "-e","POSTGRES_USER=fixture_admin","-e","POSTGRES_DB=postgres","-e","POSTGRES_PASSWORD_FILE=/keys/admin",
                "-e","POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=reject --data-checksums",
                pgimg,"postgres","-c","listen_addresses=","-c","shared_buffers=64MB",
                "-c","log_statement=none","-c","log_min_error_statement=panic").decode().strip()
            created.append(ident);exact(ident)
            wait(lambda: cmd("exec",db,"sh","-ec",
                "test $(head -1 /var/lib/postgresql/data/postmaster.pid) = 1 && pg_isready -q")==b"")
            app("seed",prefix+"-seed")
            rid=app("reader",reader,detach=True)
            wait(lambda: ready_logs(rid,b"ARCHIVE_READER_READY"))
            app("peer",prefix+"-peer")
            pid=app("portal",portal,detach=True)
            def portal_ready():
                if not exact(pid)["State"]["Running"]:
                    cmd("logs",pid)
                    raise RuntimeError("portal fixture stopped")
                return cmd("exec",portal,"python","/lab/tests/central_history_off/exercise.py","check","health")==b""
            wait(portal_ready)
            check("negatives")
            assert sql("sales_archive_auth_lab","SELECT count(*) FROM pilot.web_sessions")=="0"
            cmd("stop","-t","2",rid);check("down")
            cmd("start",rid)
            wait(lambda: ready_logs(rid,b"ARCHIVE_READER_READY",2))
            assert exact(pid)["State"]["Running"]
            check("up")
            sql("sales_history_projection","UPDATE pilot.snap SET turnover=999 WHERE restaurant_key='own'")
            check("mismatch")
            sql("sales_history_projection","UPDATE pilot.snap SET turnover=100.10 WHERE restaurant_key='own'")
            sql("sales_history_projection","UPDATE pilot.snap SET revision=repeat('b',64) WHERE restaurant_key='own'")
            check("mismatch")
            sql("sales_history_projection","UPDATE pilot.snap SET revision=repeat('a',64) WHERE restaurant_key='own'")
            sql("sales_archive_auth_lab","UPDATE protected_registry.directory SET force_status='closed' WHERE key='own'")
            check("closed")
            sql("sales_archive_auth_lab","UPDATE protected_registry.directory SET force_status='open' WHERE key='own'")
            sql("sales_archive_auth_lab","UPDATE protected_registry.accounts SET is_super_admin=false WHERE user_id=99")
            check("demoted")
            assert sql("sales_archive_auth_lab","SELECT count(*) FROM pilot.web_sessions")=="0"
            assert sql("sales_archive_auth_lab","SELECT count(*) FROM protected_registry.accounts")=="5"
            for ident in (pid,rid):
                info=exact(ident)
                assert info["HostConfig"]["ReadonlyRootfs"] and not info["HostConfig"]["CapAdd"]
            print("ARCHIVE_CLOSED_SYNTHETIC_OK; owner-only view, native central auth, isolated file proof, restart and revoke; no iiko",flush=True)
        finally:
            for ident in reversed(created):
                # Stop only exact IDs created by this invocation; no shared project cleanup.
                sp.run(docker+["rm","-f","-v",ident],env=env,check=False,stdout=sp.DEVNULL)
            for name in volumes:
                sp.run(docker+["volume","rm",name],env=env,check=False,stdout=sp.DEVNULL)
            if prepared_image is None:
                sp.run(docker+["image","rm",image],env=env,check=False,stdout=sp.DEVNULL,stderr=sp.DEVNULL)


if __name__=="__main__":
    main()
