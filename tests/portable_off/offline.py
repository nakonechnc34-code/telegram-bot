"""Offline synthetic rehearsal. Stdlib + local Docker Engine/Compose + OpenSSL."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import tarfile

HERE = Path(__file__).resolve().parent
ROLES = ("db", "iiko", "sales", "portal")
PLATFORM = "linux/amd64"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tag(role, revision):
    return f"wokker-off/{role}:{revision}"


def inventory(path, revision):
    """Match Docker tags to the actual OCI manifests, not a registry RepoDigest."""
    require(re.fullmatch("[0-9a-f]{40}", revision), "expected full Git SHA")
    with tarfile.open(path, "r:") as archive:
        def read(name):
            item = archive.getmember(name)
            require(item.isfile() and item.size < 8 * 1024**2, "invalid image metadata")
            return archive.extractfile(item).read()

        def blob(digest):
            require(re.fullmatch("sha256:[0-9a-f]{64}", digest), "invalid digest")
            data = read("blobs/" + digest.replace(":", "/"))
            require("sha256:" + hashlib.sha256(data).hexdigest() == digest, "OCI digest mismatch")
            return json.loads(data)

        by_config = {}
        for descriptor in json.loads(read("index.json"))["manifests"]:
            top = digest = descriptor["digest"]
            doc = blob(digest)
            if "manifests" in doc:
                (child,) = doc["manifests"]
                digest = child["digest"]
                doc = blob(digest)
            config = doc["config"]["digest"]
            info = blob(config)
            labels = info["config"]["Labels"]
            require(info["architecture"] == "amd64" and info["os"] == "linux"
                    and labels["org.opencontainers.image.revision"] == revision, "wrong platform/revision")
            by_config[config] = dict(manifest=digest, config=config, descriptor=top, role=labels["wokker.off"])
        images = {}
        for item in json.loads(read("manifest.json")):
            config = "sha256:" + Path(item["Config"]).stem
            record = by_config[config]
            role = record["role"]
            name = tag(role, revision)
            require([t.removeprefix("docker.io/") for t in item["RepoTags"]] == [name] and role not in images, "unexpected tag")
            images[role] = dict(record, tag=name)
        require(set(images) == set(ROLES) and len(by_config) == 4, "incomplete bundle")
        return images


def release(root, revision):
    manifest = json.loads((root / "manifest.json").read_text())
    path = root / "images.tar"
    require(manifest["commit"] == revision and manifest["platform"] == PLATFORM, "wrong release")
    require(manifest["compose"] == checksum(HERE / "compose.json") == checksum(root / "compose.json"),
            "incompatible profile")
    require(manifest["sha256"] == checksum(path), "damaged images.tar")
    require(manifest["images"] == inventory(path, revision), "inventory mismatch")
    return manifest["images"]


def run(*cmd, **kwargs):
    return sp.run(cmd, check=True, stdout=sp.PIPE, **kwargs).stdout


def identity(image):
    return {image["descriptor"], image["manifest"], image["config"]}


class Lab:
    def __init__(self, path):
        self.home = path.resolve()
        self.keys = self.home / "keys"
        self.path = self.home / "state.json"
        self.docker = ["docker", "--config", self.home / "client", "--host=unix:///var/run/docker.sock"]
        self.env = {"PATH": "/usr/local/bin:" + os.defpath, "HOME": str(self.home)}
        if self.path.is_file():
            self.state = json.loads(self.path.read_text())
            require(re.fullmatch("wokoff[0-9a-f]{20}", self.state["project"]), "invalid project")
            require(self.state["compose"] == checksum(HERE / "compose.json"), "profile changed")

    def save(self):
        tmp = self.home / "state.tmp"
        tmp.write_text(json.dumps(self.state, indent=2))
        tmp.replace(self.path)

    def engine(self, *args):
        return run(*self.docker, *args, env=self.env)

    def verify_image(self, image):
        info, = json.loads(self.engine("image", "inspect", image["tag"]))
        require(info["Id"] in identity(image), "tag moved")
        require(info["Os"] == "linux" and info["Architecture"] == "amd64", "wrong platform")
        if image["role"] == "db":
            require("PG_MAJOR=17" in info["Config"]["Env"], "require PG17")

    def load(self, root, revision):
        images = release(root, revision)
        for image in images.values():
            if self.engine("image", "ls", "-q", image["tag"]).strip():
                self.verify_image(image)
        self.engine("image", "load", "-i", root / "images.tar")
        for image in images.values():
            self.verify_image(image)
        print("IMPORT_OK", revision, flush=True)
        return images

    def compose(self, *args, **kwargs):
        env = dict(self.env, SECRETS=str(self.keys))
        env.update({key.upper() + "_IMAGE": image["tag"] for key, image in self.state["images"].items()})
        return run(*self.docker, "compose", "--env-file", "/dev/null", "-f", HERE / "compose.json",
                   "-p", self.state["project"], "--profile", "synthetic", *args, env=env, **kwargs)

    def up(self, role, replace=False):
        self.verify_image(self.state["images"][role])
        self.compose("up", "--pull", "never", "--no-build", "--no-deps", "-d", "--wait",
                     "--wait-timeout", "150", *(["--force-recreate"] if replace else []), role)

    def install(self, revision):
        require(not self.path.exists(), "use a fresh directory")
        (self.home / "client").mkdir()
        images = self.load(HERE, revision)
        self.keys.mkdir()
        (self.keys / "empty").touch()
        for name in (*ROLES[1:], "admin", "session", "login"):
            (self.keys / name).write_text(secrets.token_hex(32))
        run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
            "-keyout", self.keys / "tls.key", "-out", self.keys / "tls.crt", stderr=sp.DEVNULL)
        for file in self.keys.iterdir():
            file.chmod(0o444)  # individual UID mounts behind a 0700 directory
        self.state = dict(project="wokoff" + secrets.token_hex(10), images=images,
                          compose=checksum(HERE / "compose.json"))
        self.save()
        self.compose("config", "--quiet")
        self.up("db")
        for step in ("schema", "reports", "stack"):
            self.compose("run", "--rm", "-T", "--no-deps", "--pull", "never", "init", "init", step)
            if step == "schema":
                self.up("iiko")
        self.up("sales")
        self.up("portal")
        self.inspect()
        self.probe("login")
        self.probe("parity")

    def probe(self, mode):
        data = (self.keys / "login").read_bytes() if mode == "login" else b""
        print(self.compose("exec", "-T", "portal", "python", "bench.py", mode, input=data).decode().strip(),
              flush=True)

    def inspect(self):
        snapshot = {}
        for role in ROLES:
            cid = self.compose("ps", "-q", role).decode().strip()
            info, = json.loads(self.engine("container", "inspect", cid))
            host = info["HostConfig"]
            require(info["State"]["Health"]["Status"] == "healthy" and
                    info["Image"] in identity(self.state["images"][role]), "unhealthy or wrong image")
            require(host["NetworkMode"] == "none" and not host["PortBindings"] and
                    not host["PublishAllPorts"] and not host["Dns"], "network access")
            require(host["Memory"] > 0 and host["NanoCpus"] > 0, "missing resource cap")
            if role == "db":
                data = "/var/lib/postgresql/data"
                tmpfs = set(host.get("Tmpfs") or {})
                tmpfs.update(m["Target"] for m in (host.get("Mounts") or []) if m["Type"] == "tmpfs")
                require(data in tmpfs and
                        not any(m["Destination"] == data and m["Type"] != "tmpfs" for m in info["Mounts"]),
                        "external PGDATA")
            self.engine("exec", cid, "sh", "-ec", """
                test ! -s /etc/resolv.conf
                for file in /proc/net/tcp /proc/net/tcp6 /proc/net/udp /proc/net/udp6; do
                    if test -r "$file"; then test "$(wc -l < "$file")" -le 1; fi
                done
                test "$(ls /sys/class/net)" = lo
                test "$(cat /sys/class/net/lo/statistics/tx_packets)" = 0
            """)
            snapshot[role] = (cid, info["State"]["StartedAt"])
        rows = self.compose("exec", "-T", "db", "sh", "-ec", """
            PGPASSWORD=$(cat /keys/admin) psql -XAtq -U fixture_admin -d wokker_iiko_kernel_fixture \
            -c 'SELECT * FROM wokker_iiko_kernel_lab.publication ORDER BY restaurant,business_day'
        """)
        require(len(rows.splitlines()) == 36, "unexpected publication count")
        snapshot["iiko_rows"] = hashlib.sha256(rows).hexdigest()
        print("ISOLATED_OK", snapshot, flush=True)
        return snapshot

    def cycle(self, target=None):
        before = self.inspect()
        old = self.state["images"]["sales"]
        if target:
            self.verify_image(target)
        self.compose("stop", "sales")
        try:
            self.probe("down")
            self.state["images"]["sales"] = target or old
            self.up("sales", replace=bool(target))
            after = self.inspect()
            require(before.pop("sales") != after.pop("sales") and before == after, "restart drift")
            self.probe("read")
        except BaseException:
            self.state["images"]["sales"] = old
            self.up("sales", replace=True)
            self.probe("read")
            raise
        if target:
            self.state["previous"] = old
            self.save()
        print("SALES_ONLY_OK", self.state["images"]["sales"]["tag"], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("state", type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("install").add_argument("revision")
    switch = sub.add_parser("switch-sales")
    switch.add_argument("bundle", type=Path)
    switch.add_argument("revision")
    for action in ("restart-sales", "rollback-sales", "check", "destroy"):
        sub.add_parser(action)
    args = parser.parse_args()
    os.umask(0o077)
    if args.action == "install":
        args.state.mkdir(mode=0o700)
    require(args.state.is_dir() and not args.state.is_symlink() and args.state.stat().st_uid == os.getuid()
            and args.state.stat().st_mode & 0o077 == 0, "require private state directory")
    with (args.state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lab = Lab(args.state)
        if args.action == "install":
            lab.install(args.revision)
        elif args.action == "restart-sales":
            lab.cycle()
        elif args.action == "switch-sales":
            lab.cycle(lab.load(args.bundle, args.revision)["sales"])
        elif args.action == "rollback-sales":
            lab.cycle(lab.state["previous"])
        elif args.action == "check":
            lab.inspect()
            lab.probe("read")
        else:
            lab.compose("down", "-v", "--timeout", "8")
            for name in (*ROLES[1:], "admin", "session", "login", "tls.key", "tls.crt", "empty"):
                (lab.keys / name).unlink(missing_ok=True)
            lab.path.rename(lab.home / "destroyed.json")


if __name__ == "__main__":
    main()
