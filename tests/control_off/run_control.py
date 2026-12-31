"""One synthetic project. Reuse #951 isolation and inspect all five containers."""
from copy import deepcopy
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from unittest.mock import patch

from stage_control import prepare, ROOT
import build
from compose_profile import compose
import offline
from browser import exercise


def profile():
    config = compose()
    services = config["services"]
    config["volumes"]["control_ipc"] = {}
    services["init"]["volumes"].append("${SECRETS}/control:/keys/control:ro")
    services["portal"]["group_add"] = ["11005"]
    peer = "${SECRETS}/control-peer:/keys/control-peer:ro"
    services["portal"]["volumes"] += ["control_ipc:/ctrl:ro", peer]
    control = services["control"] = deepcopy(services["iiko"])
    control.pop("command")
    # A probe from Control's own UID must be rejected before the challenge.
    # This also prevents a stale socket from being considered healthy.
    health = ("import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(1); "
              "s.connect('/ctrl/read.sock'); assert s.makefile().readline().strip()=='[403,{}]'")
    control.update(image="${CONTROL_IMAGE:?}", user="10005:11005",
                   volumes=["pg:/var/run/postgresql:ro", "control_ipc:/ctrl",
                            "${SECRETS}/empty:/etc/resolv.conf:ro", peer,
                            "${SECRETS}/control:/keys/control:ro"],
                   healthcheck={"test": ["CMD", "python", "-c", health],
                                "interval": "2s", "timeout": "2s", "retries": 15})
    assert sum(s["cpus"] for name, s in services.items() if name != "init") <= 4
    for service in services.values():
        assert service["network_mode"] == "none" and service["pull_policy"] == "never"
        assert not {"ports", "networks", "env_file", "build"} & service.keys()
    return config


class ControlLab(offline.Lab):
    def load(self, root, revision):
        # Local build only, no registry, portable export or Sales benchmark.
        targets = offline.ROLES + ("control-a", "control-b")
        with tempfile.TemporaryDirectory() as context, patch.object(build, "prepare", prepare), \
                patch.object(build, "ROLES", targets):
            tags = build.build(Path(context), revision)
        images = {}
        for role, name in zip(targets, tags, strict=True):
            info, = json.loads(self.engine("image", "inspect", name))
            assert info["Config"]["Labels"]["org.opencontainers.image.revision"] == revision
            images[role] = dict(role=role, tag=name, config=info["Id"], descriptor=None, manifest=None)
            self.verify_image(images[role])
        self.previous = images["control"] = images.pop("control-a")
        self.candidate = images.pop("control-b")
        assert self.candidate["config"] != self.previous["config"]
        return images

    def init_control(self, mode):
        print(self.compose("run", "--rm", "-T", "--no-deps", "--pull", "never",
                           "--entrypoint", "python", "init", "control_fixture.py", mode).decode().strip())

    def up(self, role, replace=False):
        if role == "db":
            for name in ("control", "control-peer"):
                file = self.keys / name
                file.write_text(secrets.token_hex(32))
                file.chmod(0o444)
        if role == "portal":
            self.init_control("seed")
            self.up("control")
        super().up(role, replace)

    def inspect(self):
        with patch.object(offline, "ROLES", offline.ROLES + ("control",)):
            result = super().inspect()
        cid = result["control"][0]
        self.engine("exec", cid, "sh", "-ec", """
            test "$(id -u)" = 10005
            test "$(ls /keys | xargs)" = "control control-peer"
            test "$(stat -c %a /ctrl/read.sock)" = 660
            test ! -e /reader/sales.sock
        """)
        return result

    def probe(self, mode):
        data = (self.keys / "login").read_bytes() if mode == "login" else b""
        print(self.compose("exec", "-T", "portal", "python", "control_probe.py",
                           "first" if mode == "parity" else mode, input=data).decode().strip(), flush=True)

    def cycle_control(self, mode, target=None):
        before = self.inspect()
        old = self.state["images"]["control"]
        if target:
            self.verify_image(target)
        self.compose("stop", "control")
        try:
            self.probe("down")
            self.state["images"]["control"] = target or old
            start = time.monotonic()
            self.up("control", replace=bool(target))
            elapsed = round(time.monotonic() - start, 2)
            after = self.inspect()
            assert before.pop("control") != after.pop("control") and before == after
            self.probe(mode)
        except BaseException:
            self.state["images"]["control"] = old
            self.up("control", replace=True)
            self.probe("recovery")
            raise
        self.save()
        print("CONTROL_ONLY_OK", mode, (target or old)["config"], "start_to_healthy_s", elapsed, flush=True)


def main():
    if sys.argv[1:] != ["--synthetic"] or not __debug__ or os.getenv("DOCKER_CONTEXT") or os.getenv("DOCKER_HOST"):
        raise SystemExit("local synthetic Docker only")
    revision = offline.run("git", "-C", ROOT, "rev-parse", "HEAD").decode().strip()
    if offline.run("git", "-C", ROOT, "status", "--porcelain", "--untracked-files=no"):
        raise RuntimeError("require clean checkout")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp, patch.object(offline, "HERE", Path(tmp)):
        (Path(tmp) / "compose.json").write_text(json.dumps(profile()))
        lab = ControlLab(Path(tmp))
        try:
            lab.install(revision)
            portal = lab.compose("ps", "-q", "portal").decode().strip()
            exercise([*lab.docker, "exec", "-i", portal, "python", "-u", "control_probe.py", "browser"])
            lab.cycle_control("restart")
            lab.cycle_control("upgrade", lab.candidate)
            lab.cycle_control("rollback", lab.previous)
            lab.init_control("revoke")
            lab.probe("revoked")
            print("CONTROL_OFF_OK", revision)
        finally:
            if lab.path.exists():
                lab.compose("down", "-v", "--timeout", "8")


if __name__ == "__main__":
    main()
