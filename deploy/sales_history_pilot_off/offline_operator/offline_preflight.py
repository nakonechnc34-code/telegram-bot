"""Explicit local offline operator; no runtime app, source connection or network.

Default invocation is OFF. A plan must be private and independently approved.
Only PASS/HOLD is printed. The database and plaintext dump live in one
disposable bounded tmpfs-backed PostgreSQL fixture/secondary.
"""
from pathlib import Path
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess as sp
import tempfile
import time
import sys

from toc import select_toc
from protected_dump import inspect_mount, open_protected

HERE=Path(__file__).resolve().parent
PG="postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57"
DOCKER=["docker","--host=unix:///var/run/docker.sock"]
DB="sales_history_source_secondary"
PLAN_KEYS={"archive","archive_sha","archive_at","approved_name","approved_day",
           "expected_total","expected_groups","reference_approved"}


class Hold(RuntimeError):
    PHASES={"INPUT","RESOURCE","PLAN","SECONDARY","DECRYPT","RESTORE","DIRECTORY","PROOF","CLEANUP","INTERRUPTED","PROTECTED"}

    def __init__(self,phase):
        if phase not in self.PHASES:
            raise ValueError()
        self.phase=phase
        super().__init__(phase)


def cmd(*args, **kw):
    return sp.run(args,check=True,stdout=sp.PIPE,stderr=sp.DEVNULL,timeout=120,**kw).stdout


def docker(*args,**kw):
    return cmd(*DOCKER,*args,**kw)


def no_duplicate(pairs):
    out={}
    for k,v in pairs:
        if k in out:
            raise ValueError()
        out[k]=v
    return out


def private(path, limit=None):
    if not path.is_absolute() or path.resolve()!=path:
        raise ValueError()
    s=path.stat()
    if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid!=os.getuid() or (limit and s.st_size>limit):
        raise ValueError()
    return path


def safe_text(value):
    return (type(value) is str and re.fullmatch(r"[\w .-]{1,150}",value) is not None
            and value==value.strip())


def read_plan(path, protected=False):
    plan=json.loads(private(path,8192).read_text(),object_pairs_hook=no_duplicate)
    if (type(plan) is not dict or set(plan) not in (PLAN_KEYS,PLAN_KEYS|{"approved_key"})
            or plan["reference_approved"] is not True):
        raise ValueError()
    for key in ("approved_name",)+(("approved_key",) if "approved_key" in plan else ()):
        s=plan[key]
        if not safe_text(s):
            raise ValueError()
    if type(plan["approved_day"]) is not str or not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}",plan["approved_day"]):
        raise ValueError()
    day=date.fromisoformat(plan["approved_day"])
    at=datetime.fromisoformat(plan["archive_at"])
    if at.utcoffset() is None or day>=at.date() or not re.fullmatch("[0-9a-f]{64}",plan["archive_sha"]):
        raise ValueError()
    if type(plan["expected_total"]) is not str or not re.fullmatch(r"[0-9]{1,14}\.[0-9]{2}",plan["expected_total"]) or Decimal(plan["expected_total"])<=0:
        raise ValueError()
    if type(plan["expected_groups"]) is not int or not 1<=plan["expected_groups"]<=4096:
        raise ValueError()
    archive=Path(plan["archive"])
    with (open_protected(archive) if protected else private(archive).open("rb")) as src:
        actual=hashlib.file_digest(src,"sha256").hexdigest()
    if actual!=plan["archive_sha"]:
        raise ValueError()
    return plan


def prerequisites(synthetic=False):
    if os.getenv("DOCKER_CONTEXT") or os.getenv("DOCKER_HOST","unix:///var/run/docker.sock")!="unix:///var/run/docker.sock":
        raise RuntimeError()
    if not synthetic:
        if len(Path("/proc/swaps").read_text().splitlines())!=1:
            raise RuntimeError()
        info=dict((x.split(":")[0],x.split(":")[1].strip().split()[0]) for x in Path("/proc/meminfo").read_text().splitlines())
        if int(info["MemAvailable"])<4194304:
            raise RuntimeError()
        if docker("info","--format","{{.CgroupVersion}}").strip()!=b"2":
            raise RuntimeError()
    docker("image","inspect",PG)


class Secondary:
    def __init__(self):
        self.label="wokker-history-offline-"+secrets.token_hex(16)
        self.cid=None
    def inspect(self):
        item=json.loads(docker("inspect",self.label))[0]
        if (item["Config"]["Labels"].get("wokker.history.offline")!=self.label or
                (self.cid and item["Id"]!=self.cid)):
            raise RuntimeError()
        return item
    def __enter__(self):
        try:
            self.cid=docker("run","-d","--name",self.label,"--label","wokker.history.offline="+self.label,
                "--pull=never","--network=none","--read-only","--cap-drop=ALL","--security-opt=no-new-privileges",
                "--user=postgres","--pids-limit=128","--cpus=1","--memory=3g","--memory-swap=3g",
                "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=2g,mode=1777",
                "--tmpfs=/var/lib/postgresql/data:rw,noexec,nosuid,nodev,size=8m",
                "--entrypoint=/bin/sh",PG,"-ceu",
                "umask 077; initdb -D /tmp/pgdata -U postgres --auth-local=peer --auth-host=reject >/dev/null; "
                "exec postgres -D /tmp/pgdata -c listen_addresses= -c unix_socket_directories=/tmp -c unix_socket_permissions=0700").decode().strip()
        except BaseException:
            # Docker may create a container before a run error. Only our unique
            # name + label can be recovered; never sweep other containers.
            if docker("ps","-aq","--filter","label=wokker.history.offline="+self.label).strip():
                self.cid=self.inspect()["Id"]
                self.cleanup()
            raise
        try:
            item=self.inspect();cfg=item["HostConfig"]
            if (cfg["NetworkMode"]!="none" or cfg["PortBindings"] or cfg["Binds"] or cfg["Privileged"] or not cfg["ReadonlyRootfs"]
                    or "ALL" not in cfg["CapDrop"] or cfg["Memory"]!=3*1024**3 or cfg["MemorySwap"]!=cfg["Memory"]
                    or cfg["NanoCpus"]!=1000000000 or cfg["PidsLimit"]!=128
                    or set(cfg["Tmpfs"])!={"/tmp","/var/lib/postgresql/data"}
                    or any(m["Type"]!="tmpfs" for m in item["Mounts"])):
                raise RuntimeError()
            for _ in range(60):
                try:
                    if self.psql("postgres",b"SELECT current_setting('server_version_num')::int/10000=17 AND current_setting('listen_addresses')='' AND inet_server_addr() IS NULL AND session_user='postgres';\n").strip()==b"t":
                        break
                except sp.SubprocessError:
                    time.sleep(1)
            else:
                raise RuntimeError()
            self.exec("createdb","-h","/tmp","-U","postgres",DB)
            return self
        except BaseException:
            self.cleanup()
            raise
    def cleanup(self):
        if self.cid:
            self.inspect()
            docker("rm","-f","-v",self.cid)
            # Verify label is absent via a successful Docker listing; a daemon
            # failure is HOLD, not proof of removal.
            if docker("ps","-aq","--filter","label=wokker.history.offline="+self.label).strip():
                raise RuntimeError()
            self.cid=None
    def __exit__(self,*exc):
        try:
            self.cleanup()
        except Exception:
            raise Hold("CLEANUP") from None
    def exec(self,*args,**kw):
        return docker("exec","-i","--user","postgres",self.cid,*args,**kw)
    def psql(self,db,sql):
        return self.exec("psql","-h","/tmp","-U","postgres","-XqAtv","ON_ERROR_STOP=1","-d",db,input=sql)
    def decrypt_archive(self,path,expected_hash,identity=None):
        # Native age passphrase prompt/error goes straight to the controlling
        # terminal, not captured stdout/stderr or logs. For synthetic recipient
        # identity testing only, no terminal is required.
        from contextlib import nullcontext
        age=["age","-d"]+(["-i",str(identity)] if identity else [])
        tty = nullcontext(sp.DEVNULL) if identity else open("/dev/tty","wb",buffering=0)
        with tty as prompt, private(path).open("rb") as encrypted:
            if identity is None and not prompt.isatty():
                raise RuntimeError()
            if hashlib.file_digest(encrypted,"sha256").hexdigest()!=expected_hash:
                raise RuntimeError()
            encrypted.seek(0)
            with sp.Popen(age,stdin=encrypted,stdout=sp.PIPE,stderr=prompt) as dec:
                try:
                    res=sp.run([*DOCKER,"exec","-i","--user","postgres",self.cid,"sh","-ceu",
                        "umask 077; test ! -e /tmp/archive.dump; cat > /tmp/archive.dump; test -s /tmp/archive.dump"],
                             stdin=dec.stdout,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=180)
                    dec.stdout.close()
                    if dec.wait(timeout=15)!=0 or res.returncode!=0:
                        raise RuntimeError()
                finally:
                    if dec.poll() is None:
                        dec.kill();dec.wait()
            encrypted.seek(0)
            if hashlib.file_digest(encrypted,"sha256").hexdigest()!=expected_hash:
                raise RuntimeError()
        if self.exec("stat","-c","%a","/tmp/archive.dump").strip()!=b"600":
            raise RuntimeError()

    def copy_protected_dump(self,path,expected_hash):
        # Distinct opt-in: verified root600 protected local file, never plain
        # disk or symlink. Hold open the same FD across both hash checks.
        with open_protected(path) as src:
            info=os.fstat(src.fileno())
            seal=inspect_mount(path,info)
            if hashlib.file_digest(src,"sha256").hexdigest()!=expected_hash:
                raise RuntimeError()
            src.seek(0)
            res=sp.run([*DOCKER,"exec","-i","--user","postgres",self.cid,"sh","-ceu",
                "umask 077; test ! -e /tmp/archive.dump; cat > /tmp/archive.dump; test -s /tmp/archive.dump"],
                stdin=src,stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=180)
            src.seek(0)
            if (res.returncode!=0 or hashlib.file_digest(src,"sha256").hexdigest()!=expected_hash
                    or inspect_mount(path,os.fstat(src.fileno()))!=seal
                    or self.exec("stat","-c","%a","/tmp/archive.dump").strip()!=b"600"):
                raise RuntimeError()

    def accept_archive(self,path,expected_hash,identity=None,protected=False):
        try:
            if protected:
                if identity is not None:
                    raise ValueError()
                self.copy_protected_dump(path,expected_hash)
            else:
                self.decrypt_archive(path,expected_hash,identity)
        except Exception:
            raise Hold("PROTECTED" if protected else "DECRYPT") from None
        try:
            toc=self.exec("pg_restore","-l","/tmp/archive.dump").decode("utf-8")
            selected=select_toc(toc)
            self.exec("sh","-ceu","umask 077; cat > /tmp/approved.toc",input=selected.encode())
            self.exec("pg_restore","-h","/tmp","-U","postgres","-d",DB,"--use-list=/tmp/approved.toc",
                      "--exit-on-error","--single-transaction","--no-owner","--no-acl","--no-tablespaces","/tmp/archive.dump")
            actual=self.psql(DB,b"SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename;").decode().splitlines()
            if actual!=sorted(["restaurants","sales_records","sales_imports","sales_iiko_snapshots"]):
                raise RuntimeError()
            self.psql(DB,(HERE/"grants.sql").read_bytes())
        except Exception:
            raise Hold("RESTORE") from None

    def resolve(self,plan):
        # Only private stdout captured in memory. All casefolded display name
        # candidates must be unique, even if a duplicate is currently closed.
        # The surviving row must match the exact approved display name.
        try:
            name=plan["approved_name"]
            if not safe_text(name):
                raise ValueError()
            sql=("\\set approved_name '"+name+"'\n").encode()+(HERE/"resolve.sql").read_bytes()
            rows=self.psql(DB,sql).decode("utf-8").splitlines()
            if len(rows)!=1 or not safe_text(rows[0]):
                raise ValueError()
            key=rows[0]
            if "approved_key" in plan and plan["approved_key"]!=key:
                raise ValueError()
            return plan|{"approved_key":key}
        except Exception:
            raise Hold("DIRECTORY") from None

    def proof(self, plan):
        fields={k:plan[k] for k in ("approved_key","approved_name","approved_day","archive_at","archive_sha","expected_total","expected_groups")}
        # Validation above restricts all fields to safe forms. Inputs are
        # delivered via stdin, not command line/environment or Docker inspect.
        if any("'" in str(v) or "\\" in str(v) or "\n" in str(v) or "\r" in str(v) for v in fields.values()):
            raise ValueError()
        params="".join("\\set "+k+" '"+str(v)+"'\n" for k,v in fields.items())
        data=params.encode()+(HERE/"proof.sql").read_bytes()
        first=self.psql(DB,data).strip()
        second=self.psql(DB,data).strip()
        return first==second and re.fullmatch(rb"PASS\|[a-f0-9]{64}",first) is not None


def offline(plan_path, protected=False):
    try:
        prerequisites()
    except Exception:
        raise Hold("RESOURCE") from None
    try:
        plan=read_plan(plan_path,protected=protected)
    except Exception:
        raise Hold("PLAN") from None
    try:
        with Secondary() as source:
            source.accept_archive(Path(plan["archive"]),plan["archive_sha"],protected=protected)
            resolved=source.resolve(plan)
            try:
                if not source.proof(resolved):
                    raise RuntimeError()
            except Exception:
                raise Hold("PROOF") from None
    except Hold:
        raise
    except Exception:
        raise Hold("SECONDARY") from None
    return True


def main():
    if len(sys.argv)==1:
        print("OFF");return 0
    if len(sys.argv)!=3 or sys.argv[1] not in ("--offline-preflight","--protected-local-dump"):
        print("HOLD INPUT");return 78
    try:
        offline(Path(sys.argv[2]),protected=(sys.argv[1]=="--protected-local-dump"))
    except Hold as exc:
        print("HOLD "+exc.phase);return 78
    except KeyboardInterrupt:
        print("HOLD INTERRUPTED");return 78
    except Exception:
        print("HOLD SECONDARY");return 78
    print("PASS");return 0


if __name__=="__main__":
    sys.exit(main())
