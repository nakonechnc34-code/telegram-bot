"""Disposable #972 Engine only. No installation, external signer or service."""
from contextlib import closing
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess as sp
import sys
import tarfile
import tempfile
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from executor import Policy, execute
from delivery import canonical, sha, need, Hold, REPO, MODULE, ENVIRONMENT, PROFILE
from journal import Journal, Version
from orders import Orders, receipt, profile
import test_delivery as issuer

PAYLOAD = "bc66249a18d11d77fe1675309630a258ac31639f"
PARENT = "5186b455673c27df291131b9d4da1e56710c5837"


def export(lab, image, path):
    lab.engine("image", "save", "--output", str(path), image["tag"])
    # Only inspect locally exported bytes. Nothing from delivery is extracted.
    with tarfile.open(path, "r:") as archive:
        manifest, = json.load(archive.extractfile("manifest.json"))
        config = archive.extractfile(manifest["Config"]).read()
        need(manifest["RepoTags"] == [image["tag"]] and "sha256:" + sha(config) == image["id"],
             "EXPORT_BINDING")
    with path.open("rb") as stream:
        return Version(image["revision"], sha(config), hashlib.file_digest(stream, "sha256").hexdigest())


def provision(lab, root, old, candidate):
    root.chmod(0o711)
    f = issuer.Fixture(root, PAYLOAD)
    issuer.atomic(f.code / "agent.py", (HERE / "agent.py").read_bytes())
    state = root / "private"
    state.mkdir(mode=0o700)
    previous = export(lab, old, state / "base.tar")
    artifact = f.inbox / "artifact.bin"
    incoming = export(lab, candidate, artifact)
    artifact.chmod(0o444)
    policy = Policy(f.inbox, f.trust, state, issuer.TARGET, f.pins, previous, incoming,
                    receipt(lab, candidate))
    issuer.atomic(f.trust / "policy.json", canonical({
        "schema": "synthetic-trust/v1", "environment": ENVIRONMENT, "target": policy.target,
        "pins": f.pins, "initial": asdict(previous)}))
    Journal(state, policy.target, initial=previous).close()
    print("LOCAL_EXPORT_OK", incoming.source_sha, incoming.config_id, incoming.artifact_sha256,
          artifact.stat().st_size, flush=True)
    return f, policy


def publish(f, p, sequence, **patch):
    now = int(time.time())
    f.rev(sequence, issued=now - 1, expires=now + 115)
    common = dict(repository=REPO, environment=ENVIRONMENT, module=MODULE)
    build = dict(common, schema="build/v1", profile=PROFILE, profile_checks_sha256=p.checks,
                 artifact_size=(p.inbox / "artifact.bin").stat().st_size, **asdict(p.candidate))
    build.update(patch)
    approval = dict(common, schema="approval/v1", action="activate", target=p.target,
                    approval_id=f"orders-off-{sequence}", sequence=sequence,
                    base_sha=p.previous.source_sha, base_config_id=p.previous.config_id,
                    base_artifact_sha256=p.previous.artifact_sha256, source_sha=build["source_sha"],
                    config_id=build["config_id"], artifact_sha256=build["artifact_sha256"],
                    issued_at=now - 1, expires_at=now + 290, build_digest=sha(canonical(build)))
    f.sign("build", canonical(build), "builder")
    f.sign("approval", canonical(approval), "approver")
    wake = sp.check_output(f.agent + [str(f.code / "agent.py"), "--synthetic"], cwd="/",
                           env=issuer.ENV, timeout=15, close_fds=True)
    need(wake == (sha(canonical(approval)) + "\n").encode(), "NOTIFY")
    return wake.decode().strip()


def kill():
    os.kill(os.getpid(), signal.SIGKILL)


def exercise(lab, f, policy, probe, neighbors):
    fingerprint = profile(lab)[1]
    init = lab.inspect("init")

    def runtime(callback):
        return Orders(lab, policy, fingerprint, neighbors, callback)

    def verify(expected):
        with closing(Journal(policy.state, policy.target)) as log:
            need(log.pending() is None and log.active() == expected, "ACTIVE")
            need(runtime(probe).observed() == (expected, True), "ACTUAL")
        probe("up")
        return lab.inspect("orders")

    def invoke(expected, wake=None, fault=None, pending=None):
        # Each supervisor child opens its own lock, database and Engine view.
        # Only the disposable test supervisor has any fault injection code.
        pid = os.fork()
        if pid == 0:
            try:
                def checkpoint(command):
                    probe(command)
                    if fault == command:
                        kill()

                injected = False
                start, version = lab.start, lab.version

                def wrong_version(cid, image):
                    nonlocal injected
                    if fault == "version" and image["revision"] == PAYLOAD:
                        injected = True
                        # Require a mismatched SHA from the real version probe.
                        image = {**image, "revision": PARENT}
                    version(cid, image)

                def intercepted(role):
                    nonlocal injected
                    if fault == "created":
                        kill()
                    start(role)
                    if fault == "stop" and lab.images["orders"]["id"] == "sha256:" + policy.candidate.config_id:
                        lab.engine("stop", "-t", "1", lab.cids["orders"])
                        injected = True

                lab.version, lab.start = wrong_version, intercepted
                try:
                    result = execute(policy, runtime(checkpoint), wake)
                except Hold as exc:
                    result = str(exc)
                if fault in ("stop", "version"):
                    need(injected, "FAULT_NOT_REACHED")
                if fault == "commit" and result == "COMMITTED":
                    kill()
                need(result == expected, f"expected {expected}, got {result}")
                os._exit(0)
            except BaseException:
                traceback.print_exc()
                os._exit(1)
        status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        need(status == (-signal.SIGKILL if expected == "KILLED" else 0), "CHILD_EXIT")
        with closing(Journal(policy.state, policy.target)) as log:
            row = log.pending()
            need((None if row is None else row["phase"]) == pending, "DURABLE_PHASE")
        need(lab.snapshot() == neighbors and lab.inspect("init") == init, "NEIGHBOR_RESTART")
        print("EXECUTOR", expected, fault or "-", pending or "-", flush=True)

    old = policy.previous
    before = verify(old)
    wake = publish(f, policy, 1)
    invoke("WAKE", "0" * 64)
    issuer.atomic(f.inbox / "approval.sig", (f.inbox / "build.sig").read_bytes())
    invoke("SIGNATURE", wake)
    invoke("BUILD_SCOPE", publish(f, policy, 2, module="portal"))
    invoke("BUILD_PIN", publish(f, policy, 3, source_sha=PARENT))
    invoke("CANARY_PIN", publish(f, policy, 4, profile_checks_sha256="0" * 64))
    artifact = f.inbox / "artifact.bin"
    artifact.chmod(0o600)
    with artifact.open("r+b") as stream:
        first = stream.read(1)
        stream.seek(0)
        stream.write(bytes([first[0] ^ 1]))
    wake = publish(f, policy, 5)
    invoke("ARTIFACT_DIGEST", wake)
    with artifact.open("r+b") as stream:
        stream.write(first)
    artifact.chmod(0o444)
    need(verify(old) == before, "REJECT_MUTATED")

    invoke("KILLED", wake, "down", "SWITCHING")
    invoke("ROLLBACK_OK")
    before = verify(old)
    invoke("REPLAY", wake)
    need(verify(old) == before, "REPLAY_MUTATED")

    invoke("KILLED", publish(f, policy, 6), "created", "SWITCHING")
    invoke("ROLLBACK_OK")
    verify(old)

    invoke("KILLED", publish(f, policy, 7), "up", "SWITCHING")
    need(runtime(probe).observed() == (policy.candidate, True), "UNCOMMITTED_HEALTHY")
    invoke("KILLED", None, "up", "ROLLBACK_PENDING")
    invoke("ROLLBACK_OK")
    verify(old)

    invoke("ROLLBACK_OK", publish(f, policy, 8), "stop")
    verify(old)

    invoke("ROLLBACK_OK", publish(f, policy, 9), "version")
    verify(old)

    wake = publish(f, policy, 10)
    invoke("KILLED", wake, "commit")
    before = verify(policy.candidate)
    invoke("ACTIVE_OK")
    invoke("REPLAY", wake)
    need(verify(policy.candidate) == before, "COMMITTED_RESTART")
    with closing(Journal(policy.state, policy.target)) as log:
        phases = list(log.db.execute("SELECT sequence,phase FROM attempts ORDER BY sequence"))
        need([tuple(row) for row in phases] == [(n, "ROLLED_BACK") for n in range(5, 10)]
             + [(10, "COMMITTED")], "OUTCOMES")
    print("ORDERS_ONLY_OK unchanged_id_and_started_at=db,portal,tabell,control,init "
          "sigkill=5 rolled_back=5 committed=1 replay_denied=2 same_session=ok", flush=True)


def run(lab, root, scenario=exercise):
    lab.prepare()
    old, candidate = lab.build_release_images()
    lab.replace_created(old)
    for role in ("db", "init", "control", "tabell", "orders", "portal"):
        lab.start(role)
    neighbors = lab.snapshot()
    baseline = lab.inspect("orders")
    lab.canary(candidate)
    need(lab.snapshot() == neighbors and lab.inspect("orders") == baseline, "CANARY_SCOPE")
    f, policy = provision(lab, root, old, candidate)
    client = sp.Popen(["docker", "--config", str(lab.cfg), "--host=unix:///var/run/docker.sock",
                       "exec", "-i", lab.cids["portal"], "python", "check_orders.py", "--synthetic"],
                      stdin=sp.PIPE, stdout=sp.PIPE)
    try:
        def probe(command):
            data = (lab.keys / "login").read_bytes() if command == "login" else (command + "\n").encode()
            expected = "ORDERS_ACTUAL_LIST_DETAIL_ROLE_OK" if command == "login" else command.upper() + "_OK"
            client.stdin.write(data)
            client.stdin.flush()
            need(select.select([client.stdout], [], [], 40)[0], "PORTAL_TIMEOUT")
            need(client.stdout.readline().decode().strip() == expected, "PORTAL_PROBE")

        probe("login")
        scenario(lab, f, policy, probe, neighbors)
        client.stdin.close()
        need(client.wait(timeout=10) == 0, "CLIENT_EXIT")
    finally:
        if client.poll() is None:
            client.kill()
            client.wait(timeout=10)


def main(scenario=exercise):
    if len(sys.argv) != 4 or sys.argv[1] != "--synthetic":
        raise SystemExit("OFF")
    sys.path.insert(0, str(HERE.parent / "module_release_off"))
    import run as controller
    public = controller.public
    rev, state = sys.argv[3], Path(sys.argv[2])
    os.umask(0o077)
    need(state.is_absolute() and state.resolve() == state, "PRIOR_PATH")
    with tempfile.TemporaryDirectory() as cfg:
        cfg = Path(cfg)
        controller.base.guard(cfg, rev)
        rows = controller.base.prior(state, cfg)
        public.git("merge-base", "--is-ancestor", PAYLOAD, PARENT)
        public.git("merge-base", "--is-ancestor", PARENT, rev)
        public.git("diff", "--exit-code", "--quiet", PAYLOAD, rev, "--", "tests",
                   ":(exclude)tests/release_delivery_off", ":(exclude)tests/release_executor_off")
        public.git("diff", "--exit-code", "--quiet", PARENT, rev, "--", "tests/release_delivery_off")
        plan, old, candidate = controller.git_plan(PAYLOAD)
        os.environ.clear()
        os.environ.update(public.ENV)
        with tempfile.TemporaryDirectory(dir="/dev/shm") as workspace, tempfile.TemporaryDirectory(dir="/tmp") as root:
            lab = controller.ReleaseLab(cfg, Path(workspace), rows, PAYLOAD,
                                        plan=plan, old_source=old, candidate=candidate)
            try:
                run(lab, Path(root), scenario)
            finally:
                lab.cleanup()
        need(controller.base.prior(state, cfg) == rows, "PRIOR_CHANGED")
    print("EXECUTOR_SYNTHETIC_CLEAN_EXIT", rev, flush=True)


if __name__ == "__main__":
    main()
