"""Run the immutable central-entry rehearsal on the tested Debian packages only."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess as sp
import sys
import tarfile
import tempfile

REV = "c38418a3a908f80a6838cb773ed09adb0ed46704"
ARCHIVE_HASH = "be088d756dbff5200cde2d07546e0fdf78c8ffb527763d1a6a9d6d5e0574cd57"
ARCHIVE_BYTES = 236436400
FILES = {"manifest.json", "compose.json", "transport.py", "verify.py", "README.md", "images.tar"}
ARGS = ("run", "--rm", "-T", "--no-deps", "--pull", "never", "init")
SAFE_PATH = "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin"


def need(ok, what):
    if not ok:
        raise RuntimeError("HOLD " + what)


def unpack(file, dst):
    # Hash and extract the same open FD into a new private directory. No tar links or paths.
    fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_size == ARCHIVE_BYTES, "archive size")
        need(hashlib.file_digest(stream, "sha256").hexdigest() == ARCHIVE_HASH, "archive checksum")
        stream.seek(0)
        seen = set()
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for entry in archive:
                name = entry.name
                bound = 3 * 1024**3 if name == "images.tar" else 2 * 1024**2
                need(name in FILES and name not in seen and entry.isreg() and 0 < entry.size <= bound, "archive member")
                seen.add(name)
                with (dst / name).open("xb") as out, archive.extractfile(entry) as inp:
                    shutil.copyfileobj(inp, out, length=1024**2)
                need((dst / name).stat().st_size == entry.size, "archive length")
        need(seen == FILES, "archive contents")


def run(bundle):
    need(sys.flags.isolated and __debug__ and os.geteuid() == 0, "use root and python -I")
    need(not os.getenv("DOCKER_CONTEXT") and not os.getenv("DOCKER_HOST"), "use local Engine")
    need({line.split(":", 1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]} == {"lo"}, "use private net namespace")
    need(os.readlink("/proc/self/ns/net") != os.readlink("/proc/1/ns/net"), "use separate net namespace")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="entry26-") as tmp:
        root = Path(tmp)
        docker = ["docker", "--config", str(root), "--host=unix:///var/run/docker.sock"]
        env = {"HOME": str(root), "PATH": SAFE_PATH}
        def version(*args):
            return sp.check_output([*docker, *args], env=env, text=True, timeout=15).strip()
        need(version("version", "--format", "{{.Server.Version}}") == "26.1.5+dfsg1" and
             version("compose", "version", "--short").removeprefix("v") == "2.26.1-4", "unverified version")
        unpack(bundle, root)
        sys.path.insert(0, str(root))
        import verify
        from transport import identity
        base = verify.Rehearsal.compose

        def compat(self, *args, **kwargs):
            if args[:1] != ("run",):
                return base(self, *args, **kwargs)
            need(args == ARGS and not kwargs, "unexpected init request")
            # Compose 2.26 has no run --pull. Keep the explicit --pull never AND --no-build;
            # create the one selected init service without starting it. Inspect the actual
            # container ID and the already verified image before starting that exact ID.
            portal = self.state["images"]["portal"]
            self.verify_image(portal)
            profile = json.loads(base(self, "config", "--format", "json"))["services"]["init"]
            need(profile["image"].removeprefix("docker.io/") == portal["tag"] and profile.get("pull_policy") == "never"
                 and profile.get("network_mode") == "none" and "build" not in profile and not profile.get("ports")
                 and profile.get("command") == ["seed"] and profile.get("read_only") is True
                 and not profile.get("privileged") and profile.get("user") == "10004:11002", "init profile")
            base(self, "up", "--pull", "never", "--no-build", "--no-deps", "--no-start", "init")
            cid = base(self, "ps", "-a", "-q", "init").decode().strip()
            need(re.fullmatch(r"[a-f0-9]{64}", cid), "init container")
            records = json.loads(self.engine("container", "inspect", cid))
            need(len(records) == 1, "init inventory")
            info = records[0]
            host, config = info["HostConfig"], info["Config"]
            labels = config["Labels"]
            need(info["Id"] == cid and info["Image"] in identity(portal)
                 and info["State"]["Status"] == "created" and config["Cmd"] == ["seed"]
                 and config["User"] == "10004:11002"
                 and labels["com.docker.compose.project"] == self.state["project"]
                 and labels["com.docker.compose.service"] == "init"
                 and host["ReadonlyRootfs"] and not host["Privileged"] and host["NetworkMode"] == "none"
                 and not host.get("PortBindings") and not host.get("PublishAllPorts")
                 and {c.upper().removeprefix("CAP_") for c in (host.get("CapDrop") or [])} == {"ALL"}, "init container confinement")
            need(not any(m["RW"] for m in info.get("Mounts", []) if m["Type"] in {"bind", "volume"}), "init writable mount")
            self.engine("container", "start", cid)
            need(sp.check_output([*self.docker, "container", "wait", cid],
                                 env=self.env, timeout=90).strip() == b"0", "init failed")
            self.engine("container", "rm", cid)
            print("ENTRY26_OFFLINE_INIT_OK", flush=True)
            return b""

        verify.Rehearsal.compose = compat
        sys.argv = ["verify.py", "--synthetic", REV]
        # All original login/revocation/restart checks and targeted cleanup, unchanged.
        verify.main()


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--synthetic":
        raise SystemExit("OFF: --synthetic <original #959 tar.gz>")
    run(sys.argv[2])
