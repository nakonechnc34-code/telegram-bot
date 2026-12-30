#!/usr/bin/env python3
"""CI-only native Linux age prompt; the decrypted stream stays inside Debian container."""
import errno, os, pty, re, select, signal, sys, time
from pathlib import Path
assert os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("WOKKER_TARGET_RESTORE_CROSS_PLATFORM") == "1"
if len(sys.argv)!=3 or not re.fullmatch(r"[a-f0-9]{64}",sys.argv[1]):
    raise SystemExit("HOLD fixed synthetic container required")
cid,mode=sys.argv[1:]
# Every command is fixed, no real endpoints, passwords or artifact-derived commands.
age="/tmp/wokker-fixture-age"
common="set -o pipefail; "
cmds={
 "list":common+f"{age} -d /tmp/scope.dump.age | {{ pg_restore --list > /tmp/scope.toc; s=$?; cat >/dev/null; exit \"$s\"; }}",
 "wrong":common+f"{age} -d /tmp/scope.dump.age >/dev/null",
 "restore":common+f"{age} -d /tmp/scope.dump.age | pg_restore -U fixture_admin -d wokker_target_fixture --use-list=/tmp/scope.restore.toc --exit-on-error --single-transaction",
 "truncated":common+f"{age} -d /tmp/truncated.age | pg_restore -U fixture_admin -d wokker_truncated_fixture --use-list=/tmp/scope.restore.toc --exit-on-error --single-transaction",
 "abort":common+f"{age} -d /tmp/scope.dump.age | pg_restore -U fixture_admin -d wokker_abort_fixture --use-list=/tmp/scope.restore.toc --exit-on-error --single-transaction",
}
if mode not in cmds:
    raise SystemExit("HOLD unexpected synthetic mode")
# The fake phrase is public CI input, never a real credential. The remote
# age process has a real Linux controlling TTY; raw data stays in its shell pipe.
phrase=b"WrongSyntheticPhrase2026" if mode=="wrong" else b"FixtureOnlyPassphrase2026"
pid,fd=pty.fork()
if pid==0:
    os.execvp("docker",["docker","exec","-it","-u","postgres",cid,"timeout","100s","bash","-c",cmds[mode]])
buffer=bytearray(); sent=False; status=None
try:
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        ready,_,_=select.select([fd],[],[],0.1)
        if ready:
            try: chunk=os.read(fd,65536)
            except OSError as e:
                if e.errno==errno.EIO: break
                raise
            if not chunk: break
            buffer.extend(chunk)
            if len(buffer)>32768: del buffer[:-32768]
            if not sent and b"Enter passphrase:" in buffer:
                os.write(fd,phrase+b"\r"); sent=True
        done,s=os.waitpid(pid,os.WNOHANG)
        if done: status=s; break
    if status is None:
        for _ in range(50):
            done,s=os.waitpid(pid,os.WNOHANG)
            if done: status=s; break
            time.sleep(.1)
    if status is None:
        os.kill(pid,signal.SIGKILL);os.waitpid(pid,0)
        raise SystemExit("HOLD synthetic PTY deadline")
    if not sent: raise SystemExit("HOLD expected native passphrase prompt absent")
    exitcode=os.waitstatus_to_exitcode(status)
    expected_ok=mode in {"list","restore"}
    if (exitcode==0)!=expected_ok:
        # Only synthetic diagnostics. Never echo dummy phrase or row contents.
        detail=bytes(buffer).replace(phrase,b"<dummy>").decode("utf-8","replace")
        detail=re.sub(r"[\x00-\x1f\x7f]"," ",detail)[-800:]
        print("HOLD synthetic mode",mode,"exit",exitcode,detail)
        raise SystemExit(2)
    print("PASS synthetic native Linux passphrase mode",mode,"exit",exitcode)
finally:
    os.close(fd)
