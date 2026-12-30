"""Install and exercise only disposable, local Debian 13 rehearsals."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess as sp
import tempfile
import time

import capacity
import recovery

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PG = "postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57"
RUNTIME = ("portal", "sales", "iiko", "db")
SOURCES = {
    "kernel": "d08cdd764af097badd9908e3006499d9527893ca",
    "sales": "0e46cbd89fb7f6fc318a195bdc56a3633e246589",
    "collector": "e919b11975d5d0a14e2d9f26c08bc4ac566765cb",
    "private": "a4f3e49791221ea31516be964e37dbc0a253b5b3",
}


def run(*args, **kw):
    return sp.run(args, check=True, stdout=sp.PIPE, **kw).stdout


def stage(dest):
    for name in ("config.py", "db.py", "requirements.txt"):
        shutil.copyfile(ROOT/name, dest/name)
    tracked = set(run("git", "-C", ROOT, "ls-files", "-z", "--", "routes", "utils", "middleware",
                      "scripts", "frontend").decode().split("\0"))
    for folder in ("utils", "middleware", "scripts", "routes", "utils/invoice_bridge"):
        (dest/folder).mkdir(exist_ok=True)
        for src in (ROOT/folder).glob("*.py"):
            if str(src.relative_to(ROOT)) in tracked and not src.is_symlink():
                shutil.copyfile(src, dest/folder/src.name)
    (dest/"frontend").mkdir()
    for pattern in ("portal-*", "sales*.js", "sales*.css", "sales*.html", "sales-mobile*",
                    "workdesk-fir-cutout.webp", "*-fir.png", "*-gifts.png"):
        for src in (ROOT/"frontend").glob(pattern):
            if str(src.relative_to(ROOT)) in tracked and src.is_file() and not src.is_symlink():
                shutil.copyfile(src, dest/"frontend"/src.name)
    for name in ("reader.py", "seed.py"):
        shutil.copyfile(ROOT/"tests/sales_portal_lab"/name, dest/name)
    (dest/"database").mkdir()
    for number in ("002", "004", "036", "040"):
        path = next((ROOT/"database").glob(number + "_*.sql"))
        shutil.copyfile(path, dest/"database"/path.name)
    for name in ("services.py", "portal.py", "health.py", "smoke.py", "Dockerfile"):
        shutil.copyfile(HERE/name, dest/name)

    def pin(repo, source, target):
        checkout = ROOT/"_pinned"/repo
        data = run("git", "-C", checkout if checkout.is_dir() else ROOT,
                   "show", SOURCES[repo]+":"+source)
        if (dest/target).exists() and (dest/target).read_bytes() != data:
            raise RuntimeError("divergent dependency: " + source)
        (dest/target).write_bytes(data)

    pin("kernel", "tests/fixtures/modular_iiko_kernel_pg17.sql", "kernel.sql")
    pin("kernel", "utils/modular_iiko_kernel.py", "utils/modular_iiko_kernel.py")
    pin("sales", "utils/modular_sales_kernel.py", "utils/modular_sales_kernel.py")
    pin("collector", "tests/fixtures/modular_iiko_collector_gate_pg17.sql", "gate.sql")
    for path in ("utils/modular_iiko_kernel", "utils/modular_iiko_collector", "utils/iiko_sales",
                 "utils/iiko_shared_admission", "utils/iiko_shared_admission_core", "scripts/check_iiko_sales_access"):
        pin("collector", path+".py", path+".py")
    for name in ("fixture_common.py", "collector_fixture.py", "seed.sql"):
        pin("private", "tests/modular_iiko_sales_compose/"+name, "collector.sql" if name == "seed.sql" else name)


class Kit:
    def __init__(self, path):
        self.home = path.resolve()
        self.keys = self.home/"keys"
        self.state = self.home/"state.json"
        if os.getenv("DOCKER_CONTEXT") or os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock") != "unix:///var/run/docker.sock":
            raise RuntimeError("local Docker only")
        self.docker = ["docker", "--host=unix:///var/run/docker.sock"]
        if self.state.exists():
            self.config = json.loads(self.state.read_text())
            if not re.fullmatch("wokker13-[a-f0-9]{16}", self.config["project"]):
                raise RuntimeError("invalid project")

    def save(self):
        tmp = self.home/"state.tmp"
        tmp.write_text(json.dumps(self.config, indent=2))
        tmp.replace(self.state)

    def compose(self, *args, **kw):
        env = {**os.environ, "SECRETS": str(self.keys),
               **{k.upper()+"_IMAGE": v for k,v in self.config["images"].items()}}
        return run(*self.docker, "compose", "--env-file", "/dev/null", "-f", HERE/"compose.yml",
                   "-p", self.config["project"], "--profile", "synthetic", *args, env=env, **kw)

    def ids(self):
        return {s: self.compose("ps", "-q", s).decode().strip() for s in RUNTIME}

    def execute(self, service, *args, **kw):
        return self.compose("exec", "-T", service, *args, **kw)

    def new(self):
        if self.state.exists() or self.keys.exists():
            raise RuntimeError("already provisioned")
        self.keys.mkdir(mode=0o700)
        for name in ("login", "admin", "session", "sales", "portal", "iiko"):
            (self.keys/name).write_text(secrets.token_hex(32))
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
            "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1,DNS:localhost",
            "-keyout", self.keys/"tls.key", "-out", self.keys/"tls.crt", stderr=sp.DEVNULL)
        # Only individual files bind-mounted. Parent stays owner-only on host.
        for path in self.keys.iterdir():
            path.chmod(0o444)
        self.config = {"project": "wokker13-"+secrets.token_hex(8), "images": {"db": PG},
                       "builds": {}, "previous": {}}
        self.save()

    def build(self):
        rev = run("git", "-C", ROOT, "rev-parse", "HEAD").decode().strip()
        tag = self.config["project"] + ":" + secrets.token_hex(8)
        if run("git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no"):
            raise RuntimeError("build requires an unmodified tracked revision")
        with tempfile.TemporaryDirectory(dir=self.home) as directory:
            stage(Path(directory))
            image = run(*self.docker, "build", "--secret", "id=proxy_ca,src=/etc/ssl/certs/ca-certificates.crt",
                        "--build-arg", "REVISION="+rev, "--label", "wokker.fixture.build="+tag, "-t", tag, "-q", directory).decode().strip()
        self.config["builds"][tag] = image
        self.save()
        print("BUILD", tag, image, flush=True)
        return tag

    def up(self, service, *, recreate=False):
        tag = self.config["images"][service]
        if service != "db":
            actual = run(*self.docker, "image", "inspect", "-f", "{{.Id}}", tag).decode().strip()
            if actual != self.config["builds"][tag]:
                raise RuntimeError("image tag moved")
        self.compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "130",
                     *(["--force-recreate"] if recreate else []), service)

    def starts(self):
        return {s: run(*self.docker, "inspect", "-f", "{{.State.StartedAt}}", cid)
                for s,cid in self.ids().items()}

    def change(self, service, tag):
        if service == "db":
            if not re.fullmatch("postgres:17@sha256:[0-9a-f]{64}", tag):
                raise ValueError("require official PG17 digest")
            meta = json.loads(run(*self.docker, "image", "inspect", tag))[0]
            if "PG_MAJOR=17" not in meta["Config"]["Env"]:
                raise RuntimeError("major change refused")
            recovery.archive(self)
            recovery.restore(self, run)
        elif tag not in self.config["builds"]:
            raise ValueError("unknown build")
        images = self.config["images"]
        old = images[service]
        before = self.starts()
        images[service] = tag
        try:
            self.up(service, recreate=True)
            after = self.starts()
            if [s for s in RUNTIME if before[s] != after[s]] != [service]:
                raise RuntimeError("unexpected restart")
        except Exception:
            images[service] = old
            self.up(service, recreate=True)
            raise
        self.config["previous"][service] = old
        self.save()
        print("CHANGED_ONLY", service, tag, flush=True)

    def install(self):
        self.new()
        tag = self.build()
        self.config["images"].update(dict.fromkeys(("init", "portal", "iiko", "sales"), tag))
        self.save()
        self.compose("config", "--quiet")
        self.up("db")
        self.compose("run", "--rm", "-T", "--no-deps", "init", "init", "schema")
        self.up("iiko")
        self.compose("run", "--rm", "-T", "--no-deps", "init", "init", "reports")
        self.up("sales")
        self.up("portal")

    def smoke(self, mode):
        password = (self.keys/"login").read_bytes() if mode == "login" else b""
        print(self.execute("portal", "python", "smoke.py", mode, input=password).decode().strip(), flush=True)

    def verify(self):
        self.smoke("login")
        before = self.starts()
        ledger = "SELECT count(*) FROM iiko_shared_fixture_attempt"
        attempts = recovery.query(self, ledger)
        start = time.monotonic()
        self.compose("stop", "sales")
        self.smoke("down")
        self.up("sales")
        self.smoke("read")
        print("STOP_CHECK_START_READ_SECONDS", round(time.monotonic()-start, 3), flush=True)
        after = self.starts()
        assert [s for s in RUNTIME if before[s] != after[s]] == ["sales"]
        assert recovery.query(self, ledger) == attempts and int(attempts) > 0
        print("RESTART_ONLY sales ledger_unchanged", int(attempts), flush=True)
        capacity.measure(self, run)
        # Rehearse a same-major PG image replacement on the persistent volume.
        # change() first verifies the encrypted dump in another isolated cluster.
        self.change("db", PG)
        capacity.inspect(self, run)
        self.smoke("read")
        candidate = self.build()
        for service in ("sales", "iiko", "portal"):
            cookie = self.execute("portal", "cat", "/tmp/synthetic-cookie") if service == "portal" else None
            previous = self.config["images"][service]
            for image in (candidate, previous):
                self.change(service, image)
                if cookie:
                    self.execute("portal", "sh", "-ec", "umask 077; cat > /tmp/synthetic-cookie", input=cookie)
                self.smoke("read")
        assert recovery.query(self, ledger) == attempts
        self.smoke("logout")
        print("REHEARSAL_OK", flush=True)

    def close(self):
        if self.state.exists() and "portal" in self.config["images"]:
            self.compose("down", "-v", "--timeout", "8")
            for tag in self.config["builds"]:
                if not re.fullmatch(self.config["project"]+":[a-f0-9]{16}", tag):
                    raise RuntimeError("foreign image")
                run(*self.docker, "image", "rm", tag)
            print("CLEANUP_OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description="WOKKER Debian 13, synthetic data only")
    parser.add_argument("action", choices=("test", "install", "status", "build", "update", "rollback",
                                           "backup", "verify-backup", "remove-fixture"))
    parser.add_argument("--home", type=Path)
    parser.add_argument("--service", choices=RUNTIME)
    parser.add_argument("--image")
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    if not args.synthetic:
        parser.error("OFF. Use --synthetic for the isolated fixture")
    if not __debug__:
        parser.error("Python assertions required")
    os.umask(0o077)
    if args.action == "test":
        with tempfile.TemporaryDirectory(prefix="wokker13-") as work:
            kit = Kit(Path(work))
            try:
                kit.install()
                kit.verify()
            finally:
                kit.close()
        return
    if not args.home or not args.home.is_absolute():
        parser.error("--home requires an absolute, private location")
    if args.action == "install":
        args.home.mkdir(mode=0o700)
    if (args.home.is_symlink() or args.home.stat().st_uid != os.getuid()
            or args.home.stat().st_mode & 0o077):
        parser.error("expected owner-only directory")
    with (args.home/"kit.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        kit = Kit(args.home)
        if args.action == "install":
            kit.install()
            kit.smoke("login")
            kit.smoke("logout")
        elif not kit.state.is_file():
            parser.error("unknown installation")
        elif args.action == "status":
            print(kit.compose("ps").decode())
        elif args.action == "build":
            kit.build()
        elif args.action == "backup":
            recovery.archive(kit)
        elif args.action == "verify-backup":
            recovery.restore(kit, run)
        elif args.action == "remove-fixture":
            kit.close()
        else:
            if not args.service:
                parser.error("--service required")
            target = args.image if args.action == "update" else kit.config["previous"].get(args.service)
            if not target:
                parser.error("missing image or rollback target")
            kit.change(args.service, target)


if __name__ == "__main__":
    main()
