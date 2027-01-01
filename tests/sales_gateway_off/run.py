"""Hosted disposable fixture only: real PG17, native owner and private Sales."""
from pathlib import Path
import importlib.util
import json
import hashlib
import os
import secrets
import shutil
import subprocess as sp
import sys
import tarfile
import io
import tempfile
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from deploy.sales_gateway_off import pack
spec=importlib.util.spec_from_file_location("public",ROOT/"tests/central_entry_source26/entry.py")
public=importlib.util.module_from_spec(spec);spec.loader.exec_module(public)


def need(ok):
    if not ok:raise RuntimeError("HOLD fixture")


def extract(raw,target):
    with tarfile.open(fileobj=io.BytesIO(raw)) as ar:
        for m in ar.getmembers():
            p=Path(m.name);need(not p.is_absolute() and ".." not in p.parts and (m.isfile() or m.isdir()))
            dst=target/p
            if m.isdir():dst.mkdir(parents=True,exist_ok=True)
            else:
                dst.parent.mkdir(parents=True,exist_ok=True)
                with ar.extractfile(m) as r,dst.open("xb") as w:shutil.copyfileobj(r,w)


def main():
    need(sys.argv[1:]==["--synthetic-ci"] and os.getenv("GITHUB_ACTIONS")=="true"
       and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted" and not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"))
    rev=pack.git("rev-parse","HEAD").decode().strip()
    overlay=pack.payload(rev)
    prefix="wokker-sales-gateway-"+secrets.token_hex(8)
    made=[];volumes=[];images=[]
    with tempfile.TemporaryDirectory(prefix=prefix) as work:
        work=Path(work);cfg=work/"docker";cfg.mkdir()
        # Real root-only source parking/receipt, without network or runtime.
        parking=work/"parking";parking.mkdir(mode=0o700)
        sp.run(["sudo","-n","chown","0:0",parking],check=True)
        dst=parking/"link"
        cli=["sudo","-n","unshare","--net","--",sys.executable,"-I",str(ROOT/"deploy/sales_gateway_off/pack.py")]
        out=sp.check_output(cli+["--park",rev,str(dst)]).decode().split()
        need(len(out)==2 and out[0]=="SALES_GATEWAY_SOURCE_PARKED_OFF")
        need(sp.check_output(cli+["--check",rev,str(dst),out[1]]).strip()==b"SALES_GATEWAY_SOURCE_CHECKED_OFF")
        sp.run(["sudo","-n","rm","-rf",str(dst)],check=True)
        sp.run(["sudo","-n","chown",str(os.getuid())+":"+str(os.getgid()),parking],check=True)
        print("EXACT_PUBLIC_GATEWAY_SOURCE_PARK_CHECK_OK",flush=True)
        docker=["docker","--config",str(cfg),"--host=unix:///var/run/docker.sock"]
        env=public.ENV|{"DOCKER_BUILDKIT":"1"}
        def cmd(*a,**kw):
            return sp.run(docker+list(a),env=env,check=True,stdout=sp.PIPE,timeout=180,**kw).stdout
        def exact(cid):
            row,=json.loads(cmd("inspect",cid));h=row["HostConfig"]
            need(row["Id"]==cid and h["NetworkMode"]=="none" and not h["PortBindings"] and not h["Privileged"])
            return row
        def wait(fn):
            for _ in range(60):
                if fn():return
                time.sleep(1)
            raise RuntimeError("HOLD fixture readiness")
        def ready(cid,marker,prev=0):
            if not exact(cid)["State"]["Running"]:
                print(cmd("logs",cid).decode(),flush=True);raise RuntimeError("HOLD stopped fixture")
            return cmd("logs",cid).count(marker.encode())>prev
        def write(p,raw):
            p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        ctx=work/"ctx";ctx.mkdir();(ctx/"wheels").mkdir();(ctx/"app").mkdir()
        (ctx/"locked-requirements.txt").write_text(public.wheelset(ctx/"wheels",True))
        paths=["config.py","db.py","routes","utils","middleware","scripts","frontend/sales-mobile.html",
               "frontend/sales-mobile.js","frontend/sales-mobile.css","frontend/sales-mobile.webmanifest",
               "frontend/sales-mobile-192.png","frontend/sales-mobile-512.png","frontend/portal-module.js","frontend/portal-module.css"]
        extract(pack.git("archive",pack.PORTAL,*paths),ctx/"app")
        for p,raw in overlay.items():
            if p.startswith("overlay/"):write(ctx/"app"/p.removeprefix("overlay/"),raw)
        # Exact already-qualified synthetic publisher/reader files; no provider.
        write(ctx/"app/kernel.sql",overlay["review/kernel.sql"])
        write(ctx/"app/publish.sql",overlay["review/publisher-collation.sql"])
        write(ctx/"app/publisher.py",pack.show(pack.PUBLISH,"deploy/iiko_publish_off/publisher.py"))
        write(ctx/"app/native-stage-review.sql",pack.show(pack.PORTAL,"scripts/final_freeze_native_owner_stage.sql"))
        write(ctx/"app/tests/current_sales_private/exercise.py",pack.show(pack.UI,"tests/current_sales_private/exercise.py"))
        write(ctx/"app/tests/sales_gateway_off/exercise.py",pack.show(rev,"tests/sales_gateway_off/exercise.py"))
        write(ctx/"Dockerfile",pack.show(pack.UI,"tests/central_history_off/Dockerfile"))
        for role,(ref,ident) in public.BASES.items():
            cmd("pull","--platform=linux/amd64",ref)
            if json.loads(cmd("image","inspect",ref))[0]["Id"]!=ident:
                # The current hosted image store may expose an index ID.
                # Independently verify bytes of the selected config, same
                # as the exact #1016 CI transport; never relax the base pin.
                tag=prefix+"-base:"+role;cmd("tag",ref,tag);images.append(tag)
                dst=work/(role+".tar")
                cmd("image","save","--platform=linux/amd64","-o",str(dst),tag)
                with tarfile.open(dst,"r:") as ar:
                    entry,=json.load(ar.extractfile("manifest.json"))
                    need("sha256:"+hashlib.sha256(ar.extractfile(entry["Config"]).read(1024*1024)).hexdigest()==ident
                         and tag in entry["RepoTags"])
                dst.unlink()
        appimage=prefix+":portal";cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",appimage,str(ctx));images.append(appimage)
        readerctx=work/"readctx";readerctx.mkdir()
        wheel,=list((ctx/"wheels").glob("psycopg2_binary-2.9.13-*.whl"))
        raw=wheel.read_bytes()
        need(len(raw)==4281172 and hashlib.sha256(raw).hexdigest()=="930e7e58b33a4f9c39e7532d7a40147925cf3372baed4229cbebe0cf3ba9ce6b")
        write(readerctx/"wheels"/wheel.name,raw)
        write(readerctx/"requirements.txt",b"psycopg2-binary==2.9.13 --hash=sha256:930e7e58b33a4f9c39e7532d7a40147925cf3372baed4229cbebe0cf3ba9ce6b\n")
        for p in ("contract.py","reader.py"):
            write(readerctx/"app/deploy/current_sales_private"/p,pack.show(pack.SALES_STAGE,"deploy/current_sales_private/"+p))
        for p in ("modular_iiko_kernel.py","modular_sales_kernel.py"):
            write(readerctx/"app/utils"/p,pack.show(pack.PROFILE,"utils/"+p))
        write(readerctx/"Dockerfile",pack.show(pack.SALES_STAGE,"deploy/current_sales_private/Dockerfile.reader"))
        readerimage=prefix+":reader";cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",readerimage,str(readerctx));images.append(readerimage)
        pgctx=work/"pgctx";pgctx.mkdir()
        write(pgctx/"Dockerfile",("FROM "+public.BASES["postgres"][0]+"\n"
          "RUN printf '\\nwokkersales:x:10002:11002:fixture:/nonexistent:/usr/sbin/nologin\\nwokkerportal:x:10003:11003:fixture:/nonexistent:/usr/sbin/nologin\\n' >> /etc/passwd\n"
          "COPY hba.conf ident.conf /etc/wokker-fixture/\n").encode())
        write(pgctx/"hba.conf",b"local wokker_iiko_kernel_fixture wokker_sales_private_reader peer map=sales_private\n"
          b"local sales_current_auth_fixture wokker_sales_gateway_directory_reader peer map=sales_directory\n"
          b"local all all scram-sha-256\nhost all all all reject\n")
        write(pgctx/"ident.conf",b"sales_private wokkersales wokker_sales_private_reader\nsales_directory wokkerportal wokker_sales_gateway_directory_reader\n")
        pgimage=prefix+":db";cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",pgimage,str(pgctx));images.append(pgimage)
        keys=work/"keys";keys.mkdir()
        for k in ("admin","auth","publisher","session","login","ipc","native-login","native-session"):
            p=keys/k;p.write_text(secrets.token_hex(32));p.chmod(0o444)
        sp.run(["sudo","-n","chown","0:11002",keys/"ipc"],check=True)
        sp.run(["sudo","-n","chmod","440",keys/"ipc"],check=True)
        sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                "-subj","/CN=wokkeruser.ru","-addext","subjectAltName=DNS:wokkeruser.ru",
                "-keyout",keys/"tls.key","-out",keys/"tls.crt"],check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        (keys/"tls.key").chmod(0o444);(keys/"tls.crt").chmod(0o444)
        bindings=work/"bindings";bindings.mkdir()
        sp.run(["sudo","-n","chown","10004:11002",bindings],check=True)
        sp.run(["sudo","-n","chmod","770",bindings],check=True)
        pgvol,ipc=prefix+"-pg",prefix+"-ipc"
        try:
            for v in (pgvol,ipc):cmd("volume","create",v);volumes.append(v)
            db=cmd("run","-d","--name",prefix+"-db","--pull=never","--network=none",
                "--tmpfs=/var/lib/postgresql/data:rw,nosuid,nodev,size=512m",
                "-v",pgvol+":/run/postgresql","-v",str(keys/"admin")+":/keys/admin:ro",
                "-e","POSTGRES_USER=fixture_admin","-e","POSTGRES_DB=postgres",
                "-e","POSTGRES_PASSWORD_FILE=/keys/admin",
                "-e","POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=reject --data-checksums",
                pgimage,"postgres","-c","listen_addresses=","-c","unix_socket_directories=/run/postgresql",
                "-c","hba_file=/etc/wokker-fixture/hba.conf","-c","ident_file=/etc/wokker-fixture/ident.conf",
                "-c","log_statement=none","-c","log_min_error_statement=panic").decode().strip()
            made.append(db);exact(db)
            wait(lambda:sp.run(docker+["exec",db,"sh","-ec","test $(head -1 /var/lib/postgresql/data/postmaster.pid) = 1 && pg_isready -q"],
                    env=env,stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0)
            def app(action):
                user={"seed":"10004:11002","reader":"10002:11002","portal":"10003:11003"}[action]
                options=["create","--name",prefix+"-"+action,"--pull=never","--network=none","--read-only","--cap-drop=ALL",
                     "--security-opt=no-new-privileges","--pids-limit=64","--memory=512m","--memory-swap=512m",
                     "--cpus=1","--user",user,"--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
                     "-e","WOKKER_CURRENT_SALES_CI=1","-v",pgvol+":/run/postgresql:ro"]
                if action=="portal":options+=["--group-add","11002"]
                keyset={"seed":("admin","auth","publisher","login","ipc","native-login","native-session"),
                        "reader":("ipc",),"portal":("native-login","native-session","session","login","tls.crt","tls.key","ipc")}[action]
                for k in keyset:options+=["-v",str(keys/k)+":/keys/"+k+":ro"]
                if action=="seed":options+=["-v",str(bindings)+":/bindings"]
                else:
                    options+=["-v",ipc+":/reader"+("" if action=="reader" else ":ro")]
                    bound=("reader.json","source.json") if action=="reader" else ("portal.json","authority.json","directory.json")
                    for b in bound:options+=["-v",str(bindings/b)+":/bindings/"+b+":ro"]
                if action=="reader":
                    pin=sp.check_output(["sudo","-n","sha256sum",bindings/"reader.json"]).decode().split()[0]
                    target=["--armed-read-only","/bindings/reader.json",pin]
                else:
                    target=["/lab/tests/sales_gateway_off/exercise.py",action];options+=["--entrypoint","python"]
                cid=cmd(*options,readerimage if action=="reader" else appimage,*target).decode().strip()
                made.append(cid);h=exact(cid)["HostConfig"]
                need(h["ReadonlyRootfs"] and h["CapDrop"]==["ALL"] and h["PidsLimit"]==64)
                if action=="portal":need(h["GroupAdd"]==["11002"])
                return cid
            seed=app("seed");print(cmd("start","-a",seed).decode(),end="");need(exact(seed)["State"]["ExitCode"]==0)
            for n in ("reader.json","portal.json","source.json","authority.json","directory.json","fake-actual.json"):
                sp.run(["sudo","-n","chown","0:11002",bindings/n],check=True)
                sp.run(["sudo","-n","chmod","440",bindings/n],check=True)
            sp.run(["sudo","-n","chown","0:11002",bindings],check=True)
            sp.run(["sudo","-n","chmod","750",bindings],check=True)
            reader=app("reader");cmd("start",reader);wait(lambda:ready(reader,"PRIVATE_CURRENT_READER_READY"))
            portal=app("portal");cmd("start",portal);wait(lambda:ready(portal,"SALES_NATIVE_GATEWAY_READY_SYNTHETIC"))
            def client(mode):
                print(cmd("exec",portal,"python","/lab/tests/sales_gateway_off/exercise.py","client",mode).decode(),end="")
            def sql(database,stmt):
                return cmd("exec",db,"sh","-ec",
                       'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d "$1" -c "$2"',
                       "lab",database,stmt).decode().strip()
            def inventory():
                return sql("wokker_iiko_kernel_fixture",
                    "SELECT md5(string_agg(xmin::text||to_jsonb(r)::text,'|' ORDER BY to_jsonb(r)::text)) FROM wokker_iiko_publish_lab.receipt r") + \
                    sql("wokker_iiko_kernel_fixture","SELECT md5(string_agg(xmin::text||to_jsonb(r)::text,'|' ORDER BY to_jsonb(r)::text)) FROM wokker_iiko_kernel_lab.snapshot r")
            before=inventory();client("warm");client("ipc-negative")
            pstart=exact(portal)["State"]["StartedAt"];dbstart=exact(db)["State"]["StartedAt"]
            cmd("stop","--time","10",reader);client("down");cmd("start",reader)
            wait(lambda:ready(reader,"PRIVATE_CURRENT_READER_READY",prev=1));client("up")
            need(exact(portal)["State"]["StartedAt"]==pstart and exact(db)["State"]["StartedAt"]==dbstart)
            sql("sales_current_auth_fixture","UPDATE protected_registry.directory SET force_status='closed' WHERE key='fixture-Ю1'")
            client("scope-denied")
            sql("sales_current_auth_fixture","UPDATE protected_registry.directory SET force_status='open',name='Офис' WHERE key='fixture-Ю1'")
            client("scope-denied")
            sql("sales_current_auth_fixture","UPDATE protected_registry.directory SET name='Synthetic point',key='fixture-Ю2' WHERE key='fixture-Ю1'")
            client("scope-denied")
            sql("sales_current_auth_fixture","UPDATE protected_registry.directory SET key='fixture-Ю1' WHERE key='fixture-Ю2'")
            client("up")
            sql("wokker_iiko_kernel_fixture","UPDATE wokker_iiko_kernel_lab.account SET held=true");client("stale")
            sql("wokker_iiko_kernel_fixture","UPDATE wokker_iiko_kernel_lab.account SET held=false")
            client("race")
            need(sql("sales_current_auth_fixture","SELECT count(*) FROM central_pilot.web_sessions")=="0" and inventory()==before)
            print("SALES_NATIVE_DIRECTORY_CURRENT_IPC_RESTART_SCOPE_STALE_LOGOUT_NO_SOURCE_CALLS_OK",flush=True)
        finally:
            for cid in reversed(made):sp.run(docker+["rm","-f","-v",cid],env=env,check=False,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            for v in volumes:sp.run(docker+["volume","rm",v],env=env,check=False,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            for image in reversed(images):sp.run(docker+["image","rm",image],env=env,check=False,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            sp.run(["sudo","-n","chown","-R",str(os.getuid())+":"+str(os.getgid()),bindings],check=False)
            bindings.chmod(0o700)


if __name__=="__main__":main()
