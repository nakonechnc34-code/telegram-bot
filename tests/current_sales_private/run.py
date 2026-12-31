"""Synthetic CI only. Local exact-source image, isolated PostgreSQL and HTTPS."""
from pathlib import Path
import importlib.util
import json
import os
import secrets
import shutil
import subprocess as sp
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
PROFILE="91bd5f0c21343215f4e3d12f1957531e08e708b0"
PUBLISH="ea04d99b0763ed3035c176cc9d97c62e947ebe7f"
spec=importlib.util.spec_from_file_location("locked_public_inputs",REPO/"tests/central_entry_source26/entry.py")
public=importlib.util.module_from_spec(spec);spec.loader.exec_module(public)


def need(ok):
    if not ok:raise RuntimeError("HOLD current sales fixture")


def main():
    need(sys.argv[1:]==["--synthetic-ci"] and os.getenv("GITHUB_ACTIONS")=="true"
         and os.getenv("RUNNER_ENVIRONMENT")=="github-hosted" and not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"))
    prefix="wokker-current-fixture-"+secrets.token_hex(8)
    made=[];volumes=[];images=[]
    with tempfile.TemporaryDirectory(prefix=prefix) as work:
        work=Path(work);cfg=work/"docker";cfg.mkdir()
        docker=["docker","--config",str(cfg),"--host=unix:///var/run/docker.sock"]
        env=public.ENV.copy();env["DOCKER_BUILDKIT"]="1"
        def cmd(*a,**kw):
            return sp.run(docker+list(a),env=env,check=True,stdout=sp.PIPE,timeout=180,**kw).stdout
        def exact(ident,*,reader=False,app=False):
            row,=json.loads(cmd("inspect",ident));h=row["HostConfig"]
            need(row["Id"]==ident and h["NetworkMode"]=="none" and not h["PortBindings"] and not h["Privileged"])
            if app:
                need(h["ReadonlyRootfs"] and h["CapDrop"]==["ALL"] and h["PidsLimit"]==64
                     and h["Memory"]==512*1024**2 and h["MemorySwap"]==h["Memory"])
            if reader:
                dest={m["Destination"] for m in row["Mounts"]}
                need(dest=={"/run/postgresql","/reader","/bindings/reader.json","/bindings/source.json","/bindings/fake-actual.json","/keys/ipc"})
            return row
        def wait(predicate):
            for _ in range(60):
                if predicate():return
                time.sleep(1)
            raise RuntimeError("HOLD readiness")
        def logready(cid,marker,previous=0):
            row=exact(cid)
            if not row["State"]["Running"]:
                print(cmd("logs",cid).decode())
                raise RuntimeError("HOLD fixture container stopped")
            return cmd("logs",cid).count(marker.encode())>previous
        keys=work/"keys";keys.mkdir()
        for k in ("admin","auth","publisher","session","login","ipc"):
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
        ctx=work/"ctx";ctx.mkdir();(ctx/"wheels").mkdir();(ctx/"app").mkdir()
        (ctx/"locked-requirements.txt").write_text(public.wheelset(ctx/"wheels",True))
        paths=["config.py","db.py","routes","utils","middleware","scripts","deploy/central_entry_off",
               "deploy/sales_history_pilot_off/policy.py","deploy/current_sales_private","tests/current_sales_private",
               "frontend/sales-mobile.html","frontend/sales-mobile.js","frontend/sales-mobile.css",
               "frontend/sales-mobile-current.js","frontend/sales-mobile-current.css","frontend/sales-mobile.webmanifest",
               "frontend/sales-mobile-192.png","frontend/sales-mobile-512.png","frontend/portal-module.js","frontend/portal-module.css"]
        archive=sp.check_output(["git","-C",str(REPO),"archive","HEAD",*paths],env=env)
        sp.run(["tar","-xf","-","-C",ctx/"app"],input=archive,check=True)
        def show(rev,path):
            return sp.check_output(["git","-C",str(REPO),"show",rev+":"+path],env=env)
        for name in ("modular_iiko_kernel.py","modular_sales_kernel.py"):
            (ctx/"app/utils"/name).write_bytes(show(PROFILE,"utils/"+name))
        (ctx/"app/kernel.sql").write_bytes(show(PROFILE,"tests/fixtures/modular_iiko_kernel_pg17.sql"))
        (ctx/"app/publisher.py").write_bytes(show(PUBLISH,"deploy/iiko_publish_off/publisher.py"))
        pub=show(PUBLISH,"deploy/iiko_publish_off/publish.sql").decode()
        need(pub.count("restaurant text")==5 and "restaurant text COLLATE" not in pub)
        (ctx/"app/publish.sql").write_text(pub.replace("restaurant text","restaurant text COLLATE \"C\""))
        shutil.copyfile(REPO/"tests/central_history_off/Dockerfile",ctx/"Dockerfile")
        for role,(ref,ident) in public.BASES.items():
            cmd("pull","--platform=linux/amd64",ref)
            need(json.loads(cmd("image","inspect",ref))[0]["Id"]==ident)
        appimage=prefix+":run"
        cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",appimage,str(ctx));images.append(appimage)
        readerctx=work/"readerctx";readerimage=prefix+":reader"
        wheel=next((ctx/"wheels").glob("psycopg2_binary-2.9.13-*.whl"))
        rev=sp.check_output(["git","rev-parse","HEAD"],env=env,cwd=REPO).decode().strip()
        sp.run([sys.executable,"-I",REPO/"deploy/current_sales_private/prepare_reader.py","--materialize",
                rev,wheel,readerctx],env=env,cwd=REPO,check=True)
        cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",readerimage,str(readerctx));images.append(readerimage)
        # Disposable fixture's PG17 uses real OS-peer map for the reader, no
        # reader password. No HBA/role/cluster modification on any real host.
        pgctx=work/"pgctx";pgctx.mkdir()
        (pgctx/"Dockerfile").write_text("FROM "+public.BASES["postgres"][0]+"\n"
            "RUN printf '\\nwokkersales:x:10002:11002:fixture:/nonexistent:/usr/sbin/nologin\\n' >> /etc/passwd\n"
            "COPY hba.conf ident.conf /etc/wokker-fixture/\n")
        (pgctx/"hba.conf").write_text("local wokker_iiko_kernel_fixture wokker_sales_private_reader peer map=sales_private\n"
            "local all all scram-sha-256\nhost all all all reject\n")
        (pgctx/"ident.conf").write_text("sales_private wokkersales wokker_sales_private_reader\n")
        pgimage=prefix+":pg"
        cmd("build","--pull=false","--network=none","--platform=linux/amd64","-q","-t",pgimage,str(pgctx));images.append(pgimage)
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
            def app(action,name,mode="run"):
                uid={"seed":"10004","reader":"10002","portal":"10003"}[action]
                options=[mode,"--name",name,"--pull=never","--network=none","--read-only","--cap-drop=ALL",
                     "--security-opt=no-new-privileges","--pids-limit=64","--memory=512m","--memory-swap=512m",
                     "--cpus=1","--user",uid+":11002","--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
                     "-e","WOKKER_CURRENT_SALES_CI=1","-v",pgvol+":/run/postgresql:ro"]
                keyset={"seed":("admin","auth","publisher","login","ipc"),"reader":("ipc",),
                        "portal":("auth","session","login","tls.crt","tls.key","ipc")}[action]
                for k in keyset:options+=["-v",str(keys/k)+":/keys/"+k+":ro"]
                if action=="seed":options+=["-v",str(bindings)+":/bindings"]
                else:
                    options+=["-v",ipc+":/reader"+("" if action=="reader" else ":ro")]
                    bound=("reader.json","source.json","fake-actual.json") if action=="reader" else ("portal.json","authority.json")
                    for b in bound:options+=["-v",str(bindings/b)+":/bindings/"+b+":ro"]
                if action=="reader":
                    pin=sp.check_output(["sudo","-n","sha256sum",bindings/"reader.json"]).decode().split()[0]
                    target=["--armed-read-only","/bindings/reader.json",pin]
                else:
                    target=["/lab/tests/current_sales_private/exercise.py",action]
                    options+=["--entrypoint","python"]
                if mode=="run":options+=["-d"]
                cid=cmd(*options,readerimage if action=="reader" else appimage,*target).decode().strip();made.append(cid);exact(cid,reader=action=="reader",app=True)
                return cid
            seed=app("seed",prefix+"-seed","create")
            print(cmd("start","-a",seed).decode(),end="")
            need(exact(seed)["State"]["ExitCode"]==0)
            for n in ("reader.json","portal.json","source.json","authority.json","fake-actual.json"):
                sp.run(["sudo","-n","chown","0:11002",bindings/n],check=True)
                sp.run(["sudo","-n","chmod","440",bindings/n],check=True)
            sp.run(["sudo","-n","chown","0:11002",bindings],check=True)
            sp.run(["sudo","-n","chmod","750",bindings],check=True)
            reader=app("reader",prefix+"-reader")
            wait(lambda:logready(reader,"PRIVATE_CURRENT_READER_READY"))
            print(cmd("exec","-i",reader,"python","-I","-B","-c",
                 "import sys;sys.path.insert(0,'/lab');exec(sys.stdin.read())","reader-acl",
                 input=(HERE/"exercise.py").read_bytes()).decode(),end="")
            portal=app("portal",prefix+"-portal")
            wait(lambda:logready(portal,"PRIVATE_CURRENT_PORTAL_READY"))
            def client(mode):
                print(cmd("exec",portal,"python","/lab/tests/current_sales_private/exercise.py","client",mode).decode(),end="")
            def sql(database,stmt):
                return cmd("exec",db,"sh","-ec",
                       'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d "$1" -c "$2"',
                       "lab",database,stmt).decode().strip()
            def inventory():
                return sql("wokker_iiko_kernel_fixture",
                    "SELECT md5(string_agg(xmin::text||to_jsonb(r)::text,'|' ORDER BY to_jsonb(r)::text)) FROM wokker_iiko_publish_lab.receipt r") + \
                    sql("wokker_iiko_kernel_fixture","SELECT md5(string_agg(xmin::text||to_jsonb(r)::text,'|' ORDER BY to_jsonb(r)::text)) FROM wokker_iiko_kernel_lab.snapshot r")
            before=inventory()
            client("warm");client("ipc-negative")
            pstart=exact(portal)["State"]["StartedAt"];dbstart=exact(db)["State"]["StartedAt"]
            cmd("stop","--time","10",reader)
            client("down")
            cmd("start",reader)
            wait(lambda:logready(reader,"PRIVATE_CURRENT_READER_READY",previous=1))
            client("up")
            need(exact(portal)["State"]["StartedAt"]==pstart and exact(db)["State"]["StartedAt"]==dbstart)
            sql("wokker_iiko_kernel_fixture","UPDATE wokker_iiko_kernel_lab.account SET held=true")
            client("stale")
            sql("wokker_iiko_kernel_fixture","UPDATE wokker_iiko_kernel_lab.account SET held=false")
            sql("wokker_iiko_kernel_fixture","UPDATE wokker_sales_private.binding SET active=false")
            client("projection-hold")
            sql("wokker_iiko_kernel_fixture","UPDATE wokker_sales_private.binding SET active=true")
            sql("sales_current_auth_fixture","UPDATE protected_registry.directory SET force_status='closed' WHERE key='fixture-Ю1'")
            client("scope-denied")
            sql("sales_current_auth_fixture","UPDATE protected_registry.directory SET force_status='open' WHERE key='fixture-Ю1'")
            client("race")
            need(sql("sales_current_auth_fixture","SELECT count(*) FROM pilot.web_sessions")=="0")
            need(inventory()==before)
            print("CURRENT_PRIVATE_HTTP_RESTART_SCOPE_STALE_REVOKE_NO_SOURCE_CALLS_OK",flush=True)
            # Same already-verified image/projection/portal, one real browser
            # pass. Chrome and opaque relay run inside portal's network-none
            # namespace. No external URL, no host-published port or fake DTO.
            pid=exact(portal)["State"]["Pid"];need(pid>1)
            ns=int(sp.check_output(["sudo","-n","stat","-Lc","%i",f"/proc/{pid}/ns/net"]))
            need(ns!=os.stat("/proc/self/ns/net").st_ino)
            progress=work/"browser-progress";progress.mkdir(mode=0o700)
            browser=sp.Popen(["sudo","-n","nsenter","--net="+f"/proc/{pid}/ns/net","--",
                "env","-i","PATH=/usr/bin:/bin","HOME="+os.environ["HOME"],
                "PLAYWRIGHT_BROWSERS_PATH="+os.environ["PLAYWRIGHT_BROWSERS_PATH"],
                sys.executable,str(HERE/"browser.py"),str(os.getuid()),str(os.getgid()),str(keys/"tls.crt"),str(progress)],
                stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.STDOUT)
            browser.stdin.write((keys/"login").read_bytes());browser.stdin.close();browser.stdin=None
            def browser_wait(name):
                for _ in range(600):
                    if (progress/name).exists():return
                    if browser.poll() is not None:
                        print(browser.stdout.read().decode(),end="")
                        raise RuntimeError("HOLD current mobile browser")
                    time.sleep(.1)
                raise RuntimeError("HOLD browser coordination")
            def signal(name):(progress/name).touch()
            try:
                browser_wait("browser-ready")
                previous=cmd("logs",reader).count(b"PRIVATE_CURRENT_READER_READY")
                cmd("stop","--time","10",reader);signal("reader-down")
                browser_wait("browser-down-ok")
                cmd("start",reader);wait(lambda:logready(reader,"PRIVATE_CURRENT_READER_READY",previous=previous))
                signal("reader-up");browser_wait("browser-up-ok")
                sql("wokker_iiko_kernel_fixture","UPDATE wokker_iiko_kernel_lab.account SET held=true")
                signal("reader-stale");browser_wait("browser-stale-ok")
                sql("wokker_iiko_kernel_fixture","UPDATE wokker_iiko_kernel_lab.account SET held=false")
                signal("reader-restored")
                output,_=browser.communicate(timeout=90)
                print(output.decode(),end="");need(browser.returncode==0)
            finally:
                if browser.poll() is None:browser.kill();browser.wait(timeout=10)
            need(exact(portal)["State"]["StartedAt"]==pstart and exact(db)["State"]["StartedAt"]==dbstart)
            need(sql("sales_current_auth_fixture","SELECT count(*) FROM pilot.web_sessions")=="0" and inventory()==before)
            print("CURRENT_MOBILE_BROWSER_NO_ADDITIONAL_SOURCE_OR_PROJECTION_WRITE_OK",flush=True)
        finally:
            for cid in reversed(made):
                sp.run(docker+["rm","-f","-v",cid],env=env,check=False,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            for v in volumes:
                sp.run(docker+["volume","rm",v],env=env,check=False,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            for image in reversed(images):
                sp.run(docker+["image","rm",image],env=env,check=False,stdout=sp.DEVNULL,stderr=sp.DEVNULL)
            sp.run(["sudo","-n","chown","-R",str(os.getuid())+":"+str(os.getgid()),bindings],check=False)
            bindings.chmod(0o700)


if __name__=="__main__":main()
