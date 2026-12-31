"""Fixed adapter for the #972 private Engine. Never takes a command or tag from delivery."""
from dataclasses import asdict
import json
import re
import subprocess as sp

from delivery import need, sha, canonical


def profile(lab):
    path = lab.root / "compose.json"
    need(not path.is_symlink(), "PROFILE_PATH")
    doc = json.loads(path.read_bytes())
    tag = doc["services"]["orders"].pop("image")
    return tag, sha(canonical(doc))


def receipt(lab, image):
    expected = {"plan": asdict(lab.plan), "image": image["id"], "source": image["source"],
                "profile": "ORDERS_5_READ_ACTIONS_SYNTHETIC"}
    need(lab.plan.role == "orders" and lab.stage_ok == expected, "STAGE")
    return sha(canonical(expected))


class Orders:
    def __init__(self, lab, policy, pinned_profile, neighbors, probe):
        self.lab, self.policy = lab, policy
        self.template, self.neighbors, self.probe = pinned_profile, neighbors, probe

    def image(self, version):
        plan = self.lab.plan
        if version == self.policy.previous:
            role, rev, source = "orders-release-base", plan.base, plan.old_source
        else:
            need(version == self.policy.candidate, "UNKNOWN_IMAGE")
            role, rev, source = "orders-release-candidate", plan.revision, plan.new_source
        image = self.lab.release_image(role, rev, source)
        need(rev == version.source_sha and image["id"] == "sha256:" + version.config_id,
             "IMAGE_PIN")
        return image

    def configured(self):
        tag, fingerprint = profile(self.lab)
        need(fingerprint == self.template, "PROFILE_DRIFT")
        for version in (self.policy.previous, self.policy.candidate):
            image = self.image(version)
            if image["tag"] == tag:
                return version, image
        raise RuntimeError("HOLD unregistered profile image")

    def current(self):
        # Do not trust a cached CID across calls, even when the last process
        # died between atomically writing Compose and recreating Orders.
        lab = self.lab
        configured, _ = self.configured()
        cid = lab.compose("ps", "-a", "-q", "orders").decode().strip()
        need(re.fullmatch("[a-f0-9]{64}", cid), "AMBIGUOUS_TARGET")
        row, = json.loads(lab.engine("container", "inspect", cid))
        for version in (self.policy.previous, self.policy.candidate):
            if row["Image"] == "sha256:" + version.config_id:
                image = self.image(version)
                cfg = row["Config"]
                need(cfg["Entrypoint"] == ["python", "orders_peer.py"] and cfg["Cmd"] == ["--synthetic"]
                     and cfg["Labels"].get("wokker.release.sha") == version.source_sha
                     and cfg["Labels"].get("wokker.release.source") == image["source"]
                     and cfg["Labels"].get("wokker.release.role") == "orders", "TARGET_CONTRACT")
                lab.cids["orders"], lab.images["orders"] = cid, image
                lab.inspect("orders")
                return version, row, configured
        return None, row, configured

    def observed(self):
        version, row, configured = self.current()
        state = row["State"]
        if (version is None or configured != version or state["Status"] != "running"
                or state.get("Health", {}).get("Status") != "healthy"):
            return version, False
        image = self.image(version)
        try:
            self.lab.version(row["Id"], image)
            actual = self.lab.engine("exec", row["Id"], "sha256sum", "/lab/orders_peer.py")
        except (RuntimeError, sp.CalledProcessError):
            return version, False
        return version, actual.decode().split()[0] == image["source"]

    def activate(self, candidate):
        need(candidate == self.policy.candidate and
             receipt(self.lab, self.image(candidate)) == self.policy.checks, "STAGE_PIN")
        need(self.observed() == (self.policy.previous, True), "BASE_CHANGED")
        self._switch(candidate)

    def replace(self, previous, *, healthy):
        need(previous == self.policy.previous and healthy, "RESTORE_PIN")
        self._switch(previous)

    def _switch(self, target):
        lab = self.lab
        image = self.image(target)
        current, row, configured = self.current()
        rollback = target == self.policy.previous
        need(current is not None and (rollback or current == configured == self.policy.previous),
             "UNEXPECTED_TARGET")
        need(lab.snapshot() == self.neighbors, "NEIGHBOR_DRIFT")
        status = row["State"]["Status"]
        need(status in ("created", "running", "exited"), "TARGET_STATUS")
        if status == "running":
            lab.engine("stop", "-t", "5", row["Id"])
            if not rollback:
                self.probe("down")
        # A previous interrupted recreate may have written the other pinned tag.
        _, lab.images["orders"] = self.configured()
        lab.replace_created(image)
        need(lab.cids["orders"] != row["Id"], "RECREATE")
        lab.start("orders")
        need(self.observed() == (target, True), "HEALTH_VERSION")
        self.probe("up")
        need(lab.snapshot() == self.neighbors, "NEIGHBOR_DRIFT")
