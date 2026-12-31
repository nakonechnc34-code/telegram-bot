"""Explicit armed one-owner actual archive rehearsal, OFF by default.

No actual identifiers/paths in the repo, no public listeners/source writes,
no credential copying. The operator supplies only a previously independently
approved private manifest pin, never a DSN, SQL, arbitrary filters or password.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import importlib.util
import json
import os
import re
import secrets
import signal
import pty
import select
import errno
import shutil
import stat
import subprocess as sp
import sys
import tempfile
import time
from types import SimpleNamespace
import zipfile

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[1]
spec=importlib.util.spec_from_file_location("physical",REPO/"tests/central_history_physical/entry.py")
physical=importlib.util.module_from_spec(spec);spec.loader.exec_module(physical)
public=physical.public
need=public.need
sys.path.insert(0,str(HERE))
import contract

PRIOR_966="6d8bdf865840901a5e172ee8e0f388fc56e533fd"


def overlay(state,cfg,revision,work):
    prior=physical.verified_prior(state,cfg)
    ctx=work/"overlay";ctx.mkdir();app=ctx/"app";app.mkdir()
    physical.extract(revision,["deploy/central_entry_off/archive.py","tests/central_history_armed/runtime.py"],app)
    physical.extract(physical.AUTH,["deploy/sales_history_pilot_off/attest.sql"],app)
    physical.extract(physical.ARCHIVE,["deploy/sales_history_pilot_off/legacy_review",
                                    "deploy/sales_history_pilot_off/offline_operator"],app)
    for obj in (app,*app.rglob("*")):
        obj.chmod(0o755 if obj.is_dir() else 0o644)
    (ctx/"Dockerfile").write_text("FROM "+prior["tag"]+"\nUSER root\n"
      "RUN install -d -o 10002 -g 11002 -m 2750 /reader\nENV PYTHONPATH=/lab\nCOPY app/ /lab/\n"
      "USER 10003:11002\nENTRYPOINT [\"python\",\"/lab/tests/central_history_armed/runtime.py\"]\n")
    tag="wokker-armed-overlay:"+secrets.token_hex(12)
    public.docker(cfg,"build","--pull=false","--network=none","--platform=linux/amd64",
                  "--memory=1536m","--cpu-period=100000","--cpu-quota=150000",
                  "--label","wokker.armed.private="+revision,"--label","wokker.armed.prior="+prior["id"],
                  "-q","-t",tag,ctx)
    row,=json.loads(public.docker(cfg,"image","inspect",tag))
    image=row["Id"]
    need(re.fullmatch(r"sha256:[a-f0-9]{64}",image) and row["Config"]["Labels"]["wokker.armed.private"]==revision
         and row["Config"]["Labels"]["wokker.armed.prior"]==prior["id"] and row["Os"]=="linux"
         and row["Architecture"]=="amd64","overlay identity")
    need(physical.verified_prior(state,cfg)==prior,"prior changed after overlay")
    print("PILOT_OFF_LOCAL_OVERLAY_OK",flush=True)
    return tag,image,app


def load_legacy(app,image,cfg):
    # Reuse the actually verified no-network parser_child transport, never
    # run an actual workbook in the host or give its container source access.
    sys.path.insert(0,str(REPO/"tests/central_history_physical"))
    import local_adapter
    local_adapter.bind(image,public.BASES["postgres"][1],cfg)
    legacy_dir=app/"deploy/sales_history_pilot_off/legacy_review"
    sys.path.insert(0,str(legacy_dir))
    import local_runner
    need(Path(local_runner.__file__).read_bytes()==public.read(physical.ARCHIVE,"deploy/sales_history_pilot_off/legacy_review/local_runner.py"),"exact archive reviewer")
    # Change only the parser transport (same unchanged parser_child in the
    # exact verified closed overlay), never the SQL/classifier/proof checks.
    local_runner.parse_isolated=local_adapter.parse
    # The legacy module imports its sibling offline helpers via sys.path.
    # Keep the exact legacy fixture module first, not the older namesake.
    sys.path.insert(0,str(legacy_dir))
    return local_runner,local_adapter


def write_private(path,obj):
    data=json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode()
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as f:f.write(data)
    return contract.digest(data)


def synthetic_proof(legacy,adapter,work):
    """Same armed proof/role guard and isolated native HTTP stack, fake records."""
    from synthetic_test import fixture,NAME
    from local_runner_fixture import make_zip,must_hold
    fixture.PG=adapter.pg_image();fixture.DOCKER=adapter.docker_argv()
    fixture.prerequisites(synthetic=True)
    plan={"reference_approved":True,"approved_name":NAME,"approved_key":"тест-А","approved_day":"2001-01-01",
          "expected_total":"100.10","expected_groups":2,"archive_at":"2001-01-03T00:00:00+03:00"}
    plan_path=work/"plan";plan_sha=write_private(plan_path,plan)
    with make_zip(adapter.book())[0] as z:
        blob=z.fp.getvalue();manifest_sha=contract.digest(z.read("MANIFEST.json"))
    zip_path=work/"fixture.zip";zip_path.write_bytes(blob);zip_path.chmod(0o600)
    now=datetime.now(timezone.utc)
    auth={"principal":99,"current_owner_verified":True,"owner_authority_receipt_sha256":"a"*64,
          "consent_receipt_sha256":"b"*64,"checked_at":now.isoformat(),
          "expires_at":(now+timedelta(minutes=18)).isoformat()}
    proof={"plan":str(plan_path),"plan_sha256":plan_sha,"zip":str(zip_path),"zip_sha256":contract.digest(blob),
           "source_manifest_sha256":manifest_sha,"expected_files":1,"prior_independent_catalog_verified":True}
    # Test the strict externally pinned private manifest without reading a
    # real source. Its synthetic local path declarations are never connected.
    stub={"socket":str(work),"data_dir":str(work),"port":12345,"db":"synthetic_only",
          "role":"postgres","version":"170012","system_id":"123","source_identity_receipt_sha256":"d"*64}
    m={"version":"closed-archive-owner-v1","authority":auth,"source":stub,"proof":proof}
    path=work/"manifest";pin=write_private(path,m)
    arm=contract.arm_manifest(path,pin)
    must_hold(lambda:contract.arm_manifest(path,"c"*64))
    must_hold(lambda:contract.arm_manifest(path,pin,now+timedelta(hours=1)))
    bad=work/"bad-consent";badpin=write_private(bad,m|{"authority":auth|{"current_owner_verified":False}})
    must_hold(lambda:contract.arm_manifest(bad,badpin))
    path.chmod(0o644);must_hold(lambda:contract.arm_manifest(path,pin));path.chmod(0o600)
    # The disposable container's socket/data-dir are internal, not host paths.
    # This fake Arm is constructed exclusively here, never in the armed mode.
    with fixture.Secondary() as source:
        source.psql(fixture.DB,(fixture.HERE/"synthetic.sql").read_bytes())
        source.psql(fixture.DB,"""UPDATE restaurants SET name='Synthetic Place' WHERE key='тест-А';
               UPDATE sales_records SET payment_method='online' WHERE id=2;
               ALTER TABLE sales_imports ADD COLUMN filename text, ADD COLUMN file_path text;
               UPDATE sales_imports SET filename='fixture.xlsx',file_path='/data/data/uploads/sales/20010102_010203_aabbccdd.xlsx' WHERE id=1;
               DELETE FROM sales_iiko_snapshots;
               ALTER TABLE public.users ADD COLUMN is_super_admin bool, ADD COLUMN is_fired bool, ADD COLUMN position text;
               INSERT INTO public.users(user_id,is_super_admin,is_fired,position) VALUES(99,true,false,'Owner'),(98,false,false,'TU');""".encode())
        vals=source.psql(fixture.DB,b"SELECT current_database(),current_user,current_setting('server_version_num'),current_setting('data_directory'),current_setting('port'),current_setting('unix_socket_directories'),system_identifier FROM pg_control_system();").decode().strip().split("|")
        ident=dict(zip(("expected_db","expected_role","expected_version","expected_data_dir","expected_port","expected_socket","expected_system_id"),vals,strict=True))
        src=dict(zip(("db","role","version","data_dir","port","socket","system_id"),vals,strict=True))
        src["port"]=int(src["port"]);src["source_identity_receipt_sha256"]="d"*64
        m=m|{"source":src}
        arm=contract.Arm(m,pin,99,arm.deadline)
        def execute(q):return source.psql(fixture.DB,q)
        from io import BytesIO
        def verify(a=arm,data=blob):
            with zipfile.ZipFile(BytesIO(data)) as z:return contract.prove(a,legacy,z,plan,ident,execute)
        row=verify()
        must_hold(lambda:verify(contract.Arm(m,pin,98,arm.deadline)))
        must_hold(lambda:contract.prove(arm,legacy,None,plan,ident|{"expected_system_id":"0"},execute))
        source.psql(fixture.DB,b"UPDATE users SET is_fired=true WHERE user_id=99;")
        must_hold(verify)
        source.psql(fixture.DB,b"UPDATE users SET is_fired=false WHERE user_id=99;")
        with make_zip(adapter.book(121.25,-21.15))[0] as z:
            changed=z.fp.getvalue();changed_manifest=contract.digest(z.read("MANIFEST.json"))
        must_hold(lambda:verify(contract.Arm(m|{"proof":proof|{"source_manifest_sha256":changed_manifest,
                    "zip_sha256":contract.digest(changed)}},pin,99,arm.deadline),changed))
    print("PILOT_PIN_OWNER_READONLY_ARCHIVE_PROOF_FIXTURE_OK",flush=True)
    return row


def tty_fixture(argv,word,prompts,timeout=45):
    """Only for generated fake credentials: exercise identical hidden TTY path."""
    pid,fd=pty.fork()
    if pid==0:
        os.execvpe(argv[0],argv,public.ENV)
    data=b"";sent=0;limit=time.monotonic()+timeout;status=None
    patterns=[x.encode() for x in prompts]
    try:
        eof=False
        while time.monotonic()<limit:
            if not eof and select.select([fd],[],[],.2)[0]:
                try:chunk=os.read(fd,4096)
                except OSError as exc:
                    if exc.errno!=errno.EIO:raise
                    chunk=b""
                if not chunk:eof=True
                else:
                    data+=chunk
                    need(len(data)<65536,"fixture TTY output limit")
                    while sent<len(patterns) and patterns[sent] in data:
                        data=data.replace(patterns[sent],b"",1)
                        os.write(fd,word.encode()+b"\n");sent+=1
            if status is None:
                r,st=os.waitpid(pid,os.WNOHANG)
                if r==pid:status=st
            if status is not None and eof:break
            if eof:time.sleep(.02)
        if status is None:
            os.kill(pid,signal.SIGKILL);os.waitpid(pid,0)
            raise RuntimeError("HOLD fixture TTY timeout")
        marker=b"PILOT_LOCAL_AUTH_AND_SINGLE_USE_PROJECTION_OK" if len(prompts)==2 else b"PILOT_OWNER_ARCHIVE_MATCH_REVOKED_OK"
        if not (sent==len(patterns) and word.encode() not in data and os.waitstatus_to_exitcode(status)==0 and marker in data):
            print(data.replace(word.encode(),b"<redacted-fixture>").decode(errors="replace")[-5000:],flush=True)
            raise RuntimeError("HOLD fixture hidden TTY")
        print(marker.decode(),flush=True)
    finally:
        os.close(fd)

def stack(row,kind,image,pg,cfg):
    """Fresh, private PG tmpfs and UID-local services. No original socket or data mounts."""
    prefix="wokker-archive-pilot-"+secrets.token_hex(8)
    db,portal,reader=prefix+"-db",prefix+"-portal",prefix+"-reader"
    pgvol,ipc=prefix+"-pg",prefix+"-ipc"
    created=[];volumes=[];planned=[]
    docker=["docker","--config",str(cfg),"--host=unix:///var/run/docker.sock"]
    def remaining():
        seconds=(row.deadline-datetime.now(timezone.utc)).total_seconds()
        need(seconds>0,"pilot window expired")
        return max(1,min(150,int(seconds)))
    def cmd(*a,interactive=False,deadline=True,**kw):
        return sp.run(docker+list(a),env=public.ENV,check=True,
             stdout=None if interactive else sp.PIPE,
             stderr=None if interactive or kind=="synthetic" else sp.DEVNULL,
             timeout=(max(1,min(600,int((row.deadline-datetime.now(timezone.utc)).total_seconds()))) if interactive else remaining()) if deadline else 30,**kw).stdout
    def inspect(ident):
        r,=json.loads(cmd("inspect",ident));h=r["HostConfig"]
        need(r["Id"]==ident and h["NetworkMode"]=="none" and not h["PortBindings"] and not h["Privileged"],"pilot container isolation")
        return r
    def wait(ident,predicate):
        for _ in range(40):
            if inspect(ident)["State"]["Running"] is not True:
                raise RuntimeError("HOLD pilot process stopped")
            try:
                if predicate():return
            except sp.CalledProcessError:
                pass
            time.sleep(.5)
        raise RuntimeError("HOLD pilot readiness")
    with tempfile.TemporaryDirectory(prefix=prefix+"-",dir="/dev/shm") as d:
        keys=Path(d);keys.chmod(0o700)
        full={"kind":kind,"principal":row.principal,"key":row.key,"day":row.day.isoformat(),
              "amount":str(row.amount),"revision":row.revision,"deadline":row.deadline.isoformat()}
        for name,content in (("binding",full),("reader-binding",{k:v for k,v in full.items() if k not in ("principal","amount")})):
            file=keys/name;write_private(file,content);file.chmod(0o444)
        test_password=secrets.token_hex(24) if kind=="synthetic" else None
        for k in ("admin","auth","reader","writer","session"):
            f=keys/k;f.write_text(secrets.token_hex(32));f.chmod(0o444)
        sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=wokkeruser.ru",
                "-addext","subjectAltName=DNS:wokkeruser.ru","-keyout",keys/"tls.key","-out",keys/"tls.crt"],
                check=True,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=remaining())
        (keys/"tls.key").chmod(0o444);(keys/"tls.crt").chmod(0o444)
        def app(action,name,start=True):
            user={"seed":"10004","reader":"10002","portal":"10003"}[action]
            keyset={"seed":("admin","auth","reader","writer","binding"),
                    "reader":("reader","reader-binding"),
                    "portal":("auth","session","tls.crt","tls.key","binding")}[action]
            interactive=action=="seed"
            planned.append(name)
            opt=["create","--name",name,"--label","wokker.armed.run="+prefix,"--restart=no","--pull=never","--network=none","--read-only","--cap-drop=ALL",
                 "--security-opt=no-new-privileges","--pids-limit=64","--memory=512m","--memory-swap=512m",
                 "--cpus=1","--user",user+":11002","--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16m",
                 "--log-driver","none","-e","CLOSED_ARCHIVE_RUNTIME=1"]
            if interactive:opt+=["-i","-t"]
            for k in keyset:
                opt+=["-v",str(keys/k)+":/keys/"+("binding" if k=="reader-binding" else k)+":ro"]
            opt+=["-v",pgvol+":/var/run/postgresql:ro"]
            if action!="seed":
                opt+=["-v",ipc+":/reader"+("" if action=="reader" else ":ro")]
            ident=cmd(*opt,image,action).decode().strip();created.append(ident);r=inspect(ident)
            h=r["HostConfig"]
            expected_binds={opt[i+1] for i,v in enumerate(opt) if v=="-v"}
            need(r["Image"]==image and r["Config"]["User"]==user+":11002" and h["ReadonlyRootfs"]
                 and not h["CapAdd"] and "ALL" in h["CapDrop"]
                 and set(h["Binds"] or [])==expected_binds and not h.get("Mounts"),"pilot app identity and mounts")
            if action=="seed":
                if kind=="armed":
                    cmd("start","-a","-i",ident,interactive=True)
                else:
                    tty_fixture(docker+["start","-a","-i",ident],test_password,
                                ["Новый временный пароль пилота: ","Повторите новый пароль: "])
                need(inspect(ident)["State"]["ExitCode"]==0,"pilot seed failed")
            else:cmd("start",ident)
            return ident
        try:
            for v in (pgvol,ipc):
                cmd("volume","create","--label","wokker.armed.run="+prefix,v)
                info,=json.loads(cmd("volume","inspect",v))
                need(info["Name"]==v and info["Labels"].get("wokker.armed.run")==prefix,"pilot volume identity")
                volumes.append(v)
            planned.append(db)
            ident=cmd("run","-d","--name",db,"--label","wokker.armed.run="+prefix,"--restart=no","--pull=never","--network=none","--read-only","--pids-limit=128","--cpus=1.5",
                "--memory=1g","--memory-swap=1g","--security-opt=no-new-privileges","--tmpfs=/tmp:rw,nosuid,nodev,size=32m",
                "--tmpfs=/var/lib/postgresql/data:rw,nosuid,nodev,size=512m",
                "--log-driver","none" if kind=="armed" else "json-file",
                "-v",pgvol+":/var/run/postgresql","-v",str(keys/"admin")+":/keys/admin:ro",
                "-e","POSTGRES_USER=pilot_admin","-e","POSTGRES_DB=postgres","-e","POSTGRES_PASSWORD_FILE=/keys/admin",
                "-e","POSTGRES_INITDB_ARGS=--auth-local=scram-sha-256 --auth-host=reject --data-checksums",
                pg,"postgres","-c","listen_addresses=","-c","shared_buffers=64MB","-c","log_statement=none",
                "-c","log_min_error_statement=panic").decode().strip();created.append(ident)
            dbinfo=inspect(ident)
            h=dbinfo["HostConfig"]
            need(dbinfo["Image"]==pg and h["ReadonlyRootfs"] and set(h["Tmpfs"])=={"/tmp","/var/lib/postgresql/data"}
                 and set(h["Binds"] or [])=={pgvol+":/var/run/postgresql",str(keys/"admin")+":/keys/admin:ro"}
                 and not h.get("Mounts"),"pilot PG identity and tmpfs")
            wait(ident,lambda:cmd("exec",ident,"sh","-ec","test $(head -1 /var/lib/postgresql/data/postmaster.pid) = 1 && pg_isready -q")==b"")
            app("seed",prefix+"-seed")
            rid=app("reader",reader)
            wait(rid,lambda:cmd("exec",rid,"test","-S","/reader/day.sock")==b"")
            pid=app("portal",portal)
            args=["exec","--user","10003:11002",pid,"python","/lab/tests/central_history_armed/runtime.py"]
            wait(pid,lambda:cmd(*args,"health")==b"")
            if kind=="armed":
                cmd("exec","-i","-t","--user","10003:11002",pid,"python",
                    "/lab/tests/central_history_armed/runtime.py","client",interactive=True)
            else:
                tty_fixture(docker+["exec","-i","-t","--user","10003:11002",pid,"python",
                    "/lab/tests/central_history_armed/runtime.py","client"],test_password,
                    ["Временный пароль пилота: "])
            # Zero local sessions remain after actual native logout. No
            # business values/credentials emitted, no original source access.
            result=cmd("exec",db,"sh","-ec",
              'export PGPASSWORD="$(cat /keys/admin)"; exec psql -XqAt -v ON_ERROR_STOP=1 -U pilot_admin -d sales_archive_auth_pilot -c "SELECT count(*)=0 FROM pilot.web_sessions"')
            need(result.strip()==b"t","local session cleanup")
            need(remaining()>0,"pilot expiry")
        finally:
            failed=False
            # A failed create/start may have returned no ID. Recover only the
            # unique label of this invocation, never an existing project.
            for name in planned:
                try:
                    stale,=json.loads(cmd("inspect",name,deadline=False))
                except sp.CalledProcessError:
                    continue
                if stale["Config"]["Labels"].get("wokker.armed.run")!=prefix:
                    failed=True
                elif stale["Id"] not in created:
                    created.append(stale["Id"])
            for ident in reversed(created):
                try:cmd("rm","-f","-v",ident,deadline=False)
                except Exception:failed=True
            for name in volumes:
                try:cmd("volume","rm",name,deadline=False)
                except Exception:failed=True
            need(not failed,"pilot cleanup HOLD")
    print("PILOT_LOCAL_CONTAINERS_AND_SESSIONS_CLEAN_OK",flush=True)


def main():
    if len(sys.argv) not in (4,6) or sys.argv[1] not in ("--synthetic","--armed"):
        print("OFF");return 0
    mode=sys.argv[1]
    need((mode=="--synthetic" and len(sys.argv)==4) or (mode=="--armed" and len(sys.argv)==6),"invalid mode")
    state=Path(os.path.abspath(sys.argv[2]));rev=sys.argv[3]
    need(state==state.resolve(),"prior receipt path")
    with tempfile.TemporaryDirectory(prefix="wokker-armed-docker-") as cfg:
        physical.prepared_environment(cfg,rev)
        for p in (Path(__file__),HERE/"contract.py",HERE/"runtime.py",REPO/"deploy/central_entry_off/archive.py"):
            need(not p.is_symlink() and p.read_bytes()==public.read(rev,p.relative_to(REPO).as_posix()),"changed armed source")
        need(public.git("cat-file","-t",PRIOR_966).strip()==b"commit","missing exact #966")
        arm=None
        if mode=="--armed":
            need(sys.stdin.isatty() and sys.stdout.isatty(),"trusted owner TTY required")
            need(len(Path("/proc/swaps").read_text().splitlines())==1,"unexpected host swap")
            need(sp.check_output(["stat","-f","-c","%T","/dev/shm"]).strip()==b"tmpfs","private ephemeral memory required")
            arm=contract.arm_manifest(Path(sys.argv[4]),sys.argv[5])
        os.environ.clear();os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(prefix="wokker-archive-armed-") as d:
            tag,image,app=overlay(state,cfg,rev,Path(d))
            try:
                legacy,adapter=load_legacy(app,image,cfg)
                if mode=="--armed":
                    row=contract.operator_source(arm,legacy)
                    print("PILOT_PINNED_READ_ONLY_FILE_PROOF_OK",flush=True)
                    stack(row,"armed",image,public.BASES["postgres"][1],cfg)
                    print("ARMED_ARCHIVE_OWNER_PILOT_OK; no iiko; all pilot processes removed",flush=True)
                else:
                    with tempfile.TemporaryDirectory(prefix="synthetic-proof-",dir="/dev/shm") as private:
                        row=synthetic_proof(legacy,adapter,Path(private))
                        stack(row,"synthetic",image,public.BASES["postgres"][1],cfg)
                    print("ARMED_CONTRACT_SYNTHETIC_REHEARSAL_OK",flush=True)
            finally:
                public.check_label(cfg,tag,image);public.docker(cfg,"image","rm",tag)
    return 0


if __name__=="__main__":
    def interrupted(*args):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted)
    signal.signal(signal.SIGHUP,interrupted)
    try:
        sys.exit(main())
    except (Exception,KeyboardInterrupt):
        if len(sys.argv)>1 and sys.argv[1]=="--synthetic":raise
        print("ARMED_PILOT_HOLD",flush=True)
        sys.exit(78)
