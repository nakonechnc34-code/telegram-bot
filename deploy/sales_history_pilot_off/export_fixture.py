"""Only creates a disposable synthetic PG17; no host paths, ports, credentials or DSN."""
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
PG = "postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57"


def main():
    sql = (HERE / "export_fixture.sql").read_bytes()
    script = (HERE / "export_fixture.sh").read_bytes()
    command = ["docker", "--host=unix:///var/run/docker.sock", "run", "--rm", "-i",
               "--pull=never", "--network=none", "--read-only", "--cap-drop=ALL",
               "--security-opt=no-new-privileges", "--user=postgres", "--pids-limit=64",
               "--memory=512m", "--cpus=1", "--tmpfs=/tmp:rw,noexec,nosuid,size=192m",
               "--tmpfs=/var/lib/postgresql/data:rw,noexec,nosuid,size=8m",
               "--entrypoint=/bin/sh", PG, "-eu"]
    # No bind mount. The fixture SQL and shell exist only inside this container.
    subprocess.run(command, input=b"cat > /tmp/query.sql <<'END_FIXTURE'\n" + sql +
                   b"END_FIXTURE\n" + script, check=True, timeout=100)


if __name__ == "__main__":
    main()
