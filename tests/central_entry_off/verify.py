"""Single offline command from the verified archive. No live mode, DSN or host input."""
import json
import os
from pathlib import Path
import secrets
import select
import subprocess as sp
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from transport import Lab, require, run


class Rehearsal(Lab):
    def begin(self, revision):
        (self.home / "client").mkdir()
        images = self.load(HERE, revision)
        self.candidate = images.pop("candidate")
        self.base = images["probe"]
        require(self.candidate["config"] != self.base["config"], "need distinct peer builds")
        self.keys.mkdir()
        (self.keys / "empty").touch()
        for name in ("admin", "login", "session", "auth"):
            (self.keys / name).write_text(secrets.token_hex(32) + "\n")
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=wokkeruser.ru", "-addext", "subjectAltName=DNS:wokkeruser.ru",
            "-keyout", self.keys / "tls.key", "-out", self.keys / "tls.crt", stderr=sp.DEVNULL)
        for file in self.keys.iterdir():
            file.chmod(0o444)  # individual files behind two private host directories
        self.state = dict(project="wokoff" + secrets.token_hex(10), images=images)
        self.compose("config", "--quiet")
        self.up("db")
        self.compose("run", "--rm", "-T", "--no-deps", "--pull", "never", "init")
        self.up("probe")
        self.up("portal")
        self.inspect()

    def inspect(self):
        starts = {}
        for role, image in self.state["images"].items():
            cid = self.compose("ps", "-q", role).decode().strip()
            info, = json.loads(self.engine("container", "inspect", cid))
            host = info["HostConfig"]
            require(info["State"]["Health"]["Status"] == "healthy" and
                    info["Image"] in {image["manifest"], image["descriptor"], image["config"]}, "wrong service")
            require(host["NetworkMode"] == "none" and not host["Privileged"] and
                    not host["PortBindings"] and not host["PublishAllPorts"], "external access")
            self.engine("exec", cid, "sh", "-ec", """
                test ! -s /etc/resolv.conf
                test "$(ls /sys/class/net)" = lo
                test "$(cat /sys/class/net/lo/statistics/tx_packets)" = 0
                for file in /proc/net/tcp /proc/net/tcp6 /proc/net/udp /proc/net/udp6; do
                    if test -r "$file"; then test "$(wc -l < "$file")" -le 1; fi
                done
            """)
            if role == "probe":
                self.engine("exec", cid, "sh", "-ec", """
                    test "$(id -u)" = 10002 && test ! -e /keys && test ! -S /var/run/postgresql/.s.PGSQL.5432
                    test "$(stat -c %a /reader/entry.sock)" = 660
                """)
            if role == "portal":
                self.engine("exec", cid, "sh", "-ec", """
                    test "$(id -u)" = 10003 && test ! -e /keys/admin && test ! -e /keys/login
                    test "$(stat -c %a /tmp/entry.sock)" = 600
                """)
            starts[role] = (cid, info["State"]["StartedAt"])
        return starts

    def sql(self, command):
        # Only constants below, only the newly created synthetic PG17 service.
        return self.compose("exec", "-T", "db", "sh", "-ec", """
          export PGPASSWORD="$(cat /keys/admin)"
          exec psql -XqAt -v ON_ERROR_STOP=1 -U fixture_admin -d sales_history_auth_fixture
        """, input=command.encode()).strip()

    def expect(self, mode):
        line = (self.keys / "login").read_bytes() if mode == "login" else (mode + "\n").encode()
        self.client.stdin.write(line)
        self.client.stdin.flush()
        require(select.select([self.client.stdout], [], [], 40)[0], "check timed out")
        message = self.client.stdout.readline().decode().strip()
        require(message.split(" ", 1)[0] == mode.upper() + "_OK", "failed: " + mode)
        print(message, flush=True)

    def cycle(self, name, image=None):
        previous = self.state["images"]["probe"]
        self.verify_image(image or previous)
        before = self.inspect()
        self.compose("stop", "probe")
        try:
            self.expect("down")
            self.state["images"]["probe"] = image or previous
            start = time.monotonic()
            self.up("probe", replace=bool(image))
            seconds = round(time.monotonic() - start, 2)
            after = self.inspect()
            require(before.pop("probe") != after.pop("probe") and before == after, "unexpected restart")
            self.expect("up")
        except BaseException:
            self.state["images"]["probe"] = previous
            self.up("probe", replace=True)
            raise
        print("PEER_ONLY_OK", name, seconds, self.state["images"]["probe"]["config"], flush=True)

    def check(self):
        self.expect("login")
        self.sql("UPDATE web_sessions SET last_used_at=now()-interval '1 day' WHERE user_id=99;")
        self.expect("up")
        require(self.sql("""SELECT count(*) FROM web_sessions WHERE user_id=99
             AND token ~ '^[0-9a-f]{64}$' AND last_used_at > now()-interval '1 minute';""") == b"2", "TTL")
        self.sql("UPDATE users SET is_super_admin=false WHERE user_id=99;")
        self.expect("denied")
        self.sql("UPDATE users SET is_super_admin=true WHERE user_id=99; UPDATE restaurants SET force_status='closed' WHERE key='own';")
        self.expect("denied")
        self.sql("UPDATE restaurants SET force_status='open' WHERE key='own'; UPDATE web_sessions SET last_used_at=now()-interval '31 days' WHERE user_id=95;")
        self.expect("expired")
        self.cycle("restart")
        self.cycle("upgrade", self.candidate)
        self.cycle("rollback", self.base)
        self.compose("exec", "-T", "probe", "touch", "/tmp/pause")
        self.expect("start")
        self.compose("exec", "-T", "probe", "sh", "-ec",
                     "for i in $(seq 1 80); do test ! -f /tmp/waiting || exit 0; sleep 0.05; done; exit 1")
        self.expect("logout")
        self.compose("exec", "-T", "probe", "mv", "/tmp/pause", "/tmp/release")
        self.expect("revoked")
        self.inspect()
        print("CENTRAL_ENTRY_OK HTTPS TTL role directory expiry logout in-flight denied; Sales/iiko/Telegram OFF")


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "--synthetic" or not __debug__:
        raise SystemExit("OFF")
    if os.getenv("DOCKER_CONTEXT") or os.getenv("DOCKER_HOST"):
        raise SystemExit("local Docker only")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="wokentry-", dir="/dev/shm") as tmp:
        lab = Rehearsal(Path(tmp))
        try:
            lab.begin(sys.argv[2])
            portal = lab.compose("ps", "-q", "portal").decode().strip()
            with sp.Popen([*lab.docker, "exec", "-i", portal, "python", "-I", "check.py", "check"],
                          stdin=sp.PIPE, stdout=sp.PIPE, env=lab.env) as lab.client:
                lab.check()
                lab.client.stdin.close()
                require(lab.client.wait(timeout=10) == 0, "client failed")
        finally:
            if hasattr(lab, "state"):
                lab.compose("down", "-v", "--timeout", "8")


if __name__ == "__main__":
    main()
