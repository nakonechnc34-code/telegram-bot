"""No real input accepted. Rehearse age, pg_dump TOC, narrow restore and proof."""
from pathlib import Path
import tempfile
import json
import hashlib
import os
import subprocess as sp
import importlib.util
import sys
import pty
import select
import time
import signal
import errno

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("offline_preflight_impl",HERE/"offline_preflight.py")
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)


def native_prompt(action, confirmations):
    """Prove native TTY passphrase prompt with artificial passphrase only."""
    password=b"synthetic-fixture-only-passphrase"
    pid,fd=pty.fork()
    if pid==0:
        try:
            action()
        except BaseException:
            os._exit(1)
        os._exit(0)
    remaining=list(confirmations)
    pending=b""
    deadline=time.monotonic()+45
    try:
        while time.monotonic()<deadline:
            ready,_,_=select.select([fd],[],[],.2)
            if not ready:
                continue
            try:
                data=os.read(fd,4096)
            except OSError as exc:
                if exc.errno==errno.EIO:
                    break
                raise
            if not data:
                break
            pending=(pending+data.lower())[-8192:]
            if remaining and remaining[0] in pending:
                os.write(fd,password+b"\n")
                pending=b""
                remaining.pop(0)
        else:
            raise TimeoutError("native prompt deadline")
        _,status=os.waitpid(pid,0)
        pid=None
        assert status==0 and not remaining
    finally:
        if pid is not None:
            try: os.kill(pid,signal.SIGKILL)
            except ProcessLookupError: pass
            os.waitpid(pid,0)
        os.close(fd)


def main():
    mod.prerequisites(synthetic=True)
    with tempfile.TemporaryDirectory(prefix="wokker-history-test-",dir="/dev/shm") as d:
        path=Path(d);key=path/"key";archive=path/"archive.age";planfile=path/"plan.json"
        mod.cmd("age-keygen","-o",str(key))
        recipient=mod.cmd("age-keygen","-y",str(key)).decode().strip()
        with mod.Secondary() as source:
            source.psql(mod.DB,(HERE/"synthetic.sql").read_bytes())
            dump=source.exec("pg_dump","-h","/tmp","-U","postgres","-Fc",mod.DB)
        archive.write_bytes(mod.cmd("age","-r",recipient,input=dump))
        archive.chmod(0o600)
        plan={"archive":str(archive),"archive_sha":hashlib.sha256(archive.read_bytes()).hexdigest(),
              "archive_at":"2001-01-03T00:00:00+03:00",
              "approved_name":"Тестовая точка","approved_day":"2001-01-01",
              "expected_total":"100.10","expected_groups":2,"reference_approved":True}
        planfile.write_text(json.dumps(plan));planfile.chmod(0o600)
        plan=mod.read_plan(planfile)
        with mod.Secondary() as dest:
            dest.accept_archive(archive,plan["archive_sha"],key)
            resolved=dest.resolve(plan)
            assert resolved["approved_key"]=="тест-А" and dest.proof(resolved)
            assert dest.resolve(plan|{"approved_key":"тест-А"})==resolved
            for patch in ({"approved_key":"other"},{"approved_name":"Other missing"},{"approved_name":"тестовая точка"}):
                try: dest.resolve(plan|patch)
                except mod.Hold as exc: assert exc.phase=="DIRECTORY"
                else: raise AssertionError("incorrect directory resolution")
            for bad,undo in [
                ("INSERT INTO restaurants VALUES ('duplicate','тестовая точка','closed',NULL)","DELETE FROM restaurants WHERE key='duplicate'"),
                ("UPDATE restaurants SET force_status='closed' WHERE key='тест-А'","UPDATE restaurants SET force_status='open' WHERE key='тест-А'"),
            ]:
                dest.psql(mod.DB,bad.encode())
                try: dest.resolve(plan)
                except mod.Hold as exc: assert exc.phase=="DIRECTORY"
                else: raise AssertionError("ambiguous/closed directory accepted")
                assert not dest.proof(resolved)
                dest.psql(mod.DB,undo.encode())
            dest.psql(mod.DB,b"INSERT INTO restaurants VALUES ('office','Office','open',NULL)")
            try: dest.resolve(plan|{"approved_name":"Office"})
            except mod.Hold as exc: assert exc.phase=="DIRECTORY"
            else: raise AssertionError("office accepted")
            for patch in ({"expected_total":"100.11"},{"expected_groups":1},{"approved_key":"other"},
                          {"approved_day":"2001-01-02"},{"archive_at":"2001-01-01T21:01:00+00:00"}):
                assert not dest.proof(resolved|patch)
            # Controlled fixture mutations only; re-prove after restoring each.
            for bad,undo in [
                ("UPDATE sales_records SET import_id=NULL WHERE id=2","UPDATE sales_records SET import_id=1 WHERE id=2"),
                ("UPDATE sales_records SET total_amount=NULL WHERE id=2","UPDATE sales_records SET total_amount=-20.15 WHERE id=2"),
                ("UPDATE sales_records SET extra_data='{}' WHERE id=2","UPDATE sales_records SET extra_data='{\"opening_hour\":\"13\"}' WHERE id=2"),
                ("UPDATE sales_imports SET rows_count=3 WHERE id=1","UPDATE sales_imports SET rows_count=2 WHERE id=1"),
                ("UPDATE sales_imports SET status='processing' WHERE id=1","UPDATE sales_imports SET status='completed' WHERE id=1"),
                ("UPDATE sales_iiko_snapshots SET observed_at='2001-01-01 20:59:59+00'","UPDATE sales_iiko_snapshots SET observed_at='2001-01-02 00:02:00+03'"),
                ("UPDATE sales_iiko_snapshots SET fingerprint='bad'","UPDATE sales_iiko_snapshots SET fingerprint=repeat('a',64)"),
                ("UPDATE restaurants SET force_status='closed' WHERE key='тест-А'","UPDATE restaurants SET force_status='open' WHERE key='тест-А'"),
            ]:
                dest.psql(mod.DB,bad.encode())
                assert not dest.proof(resolved)
                dest.psql(mod.DB,undo.encode())
                assert dest.proof(resolved)
            # Source PII objects and unapproved routines were never restored.
            assert dest.psql(mod.DB,b"SELECT to_regclass('public.users') IS NULL AND to_regprocedure('public.unneeded()') IS NULL;").strip()==b"t"
            for denied in ("SELECT employee_name FROM public.sales_records","UPDATE public.sales_records SET total_amount=0"):
                try:
                    dest.psql(mod.DB,("SET ROLE sales_history_extract;"+denied).encode())
                except sp.SubprocessError:
                    pass
                else:
                    raise AssertionError("unexpected ACL")
        synthetic_dump=path/"synthetic.dump"
        synthetic_dump.write_bytes(dump);synthetic_dump.chmod(0o600)
        protected=path/"passphrase.age"
        def encrypt():
            os.execvp("age",["age","-p","-o",str(protected),str(synthetic_dump)])
        native_prompt(encrypt,[b"enter passphrase",b"confirm passphrase"])
        protected.chmod(0o600)
        digest=hashlib.sha256(protected.read_bytes()).hexdigest()
        with mod.Secondary() as secondary:
            native_prompt(lambda:secondary.accept_archive(protected,digest),[b"enter passphrase"])
            assert secondary.proof(secondary.resolve(plan|{"archive_sha":digest}))
        print("NATIVE_TERMINAL_FIXTURE_PASS")
        try:
            mod.read_plan(planfile)  # succeeds before deliberate corruption
            archive.write_bytes(archive.read_bytes()+b"changed")
            mod.read_plan(planfile)
        except ValueError:
            pass
        else:
            raise AssertionError("wrong archive digest accepted")
    print("OFFLINE_OPERATOR_FIXTURE_PASS")


if __name__=="__main__":
    main()
