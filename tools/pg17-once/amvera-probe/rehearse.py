"""Run in the isolated runtime, synthetic password only. No live DB or network."""
import os
from pathlib import Path
import subprocess
import sys

mode=sys.argv[1]
state=Path("/state")
tmp=Path("/run/wokker-probe")
secret="s:e\\cret"
env={"WOKKER_PROBE_HOST":"aws-0-eu-central-1.pooler.supabase.com",
     "WOKKER_PROBE_USER":"postgres."+"a"*20,
     "WOKKER_PROBE_PASSWORD":secret}
bootstrap="/opt/probe/bootstrap"
def run(args, expected, *, injected=env):
    p=subprocess.run([bootstrap,*args],env=injected,stdin=subprocess.DEVNULL,
                     capture_output=True,timeout=10)
    assert p.returncode==(0 if expected in (b"OFF\n",b"SCHEMA_OK\n") else 1),(p.returncode,p.stdout,p.stderr,sorted(x.name for x in state.iterdir()), (state/"fixture.failure").read_text() if (state/"fixture.failure").exists() else None)
    assert p.stdout==expected and not p.stderr
    assert secret.encode() not in p.stdout+p.stderr
    assert not list(tmp.iterdir()), "credential or temp config remained"

p=subprocess.run([bootstrap,"preflight"],env={},capture_output=True,timeout=10)
assert p.returncode==0 and p.stdout==b"RUNTIME=1 SECRET_ABSENT=1 TMPFS=1 STATE=1 CONFIG_RO=1 CLEAN_TMP=1 ARMED=1\nPREFLIGHT_OK\n"
assert not p.stderr and not (state/"probe.attempted").exists()
p=subprocess.run([bootstrap,"preflight"],env=env,capture_output=True,timeout=10)
assert p.returncode==1 and b"SECRET_ABSENT=0" in p.stdout and p.stdout.endswith(b"HOLD\n")
assert not p.stderr and secret.encode() not in p.stdout
assert not (state/"probe.attempted").exists()
run([],b"OFF\n")
run(["export-approved"],b"HOLD\n")
run(["upload-approved"],b"HOLD\n")
run(["probe"],b"HOLD\n",injected=dict(env,DATABASE_URL="not-permitted"))
assert not (state/"probe.attempted").exists()
actual=env if mode!="bad-password" else dict(env,WOKKER_PROBE_PASSWORD="wrong")
run(["probe"],b"SCHEMA_OK\n" if mode=="ok" else b"HOLD\n",injected=actual)
assert (state/"probe.attempted").read_text()=="a"*32
assert (state/"schema.ok").exists()==(mode=="ok")
before=(state/"probe.attempted").stat().st_ino
run(["probe"],b"HOLD\n")
assert (state/"probe.attempted").stat().st_ino==before
assert not any((state/p).exists() for p in ("archive.age","archive.partial","manifest.json","export.attempted","upload.attempted"))
print("BOOTSTRAP_OK",mode)
