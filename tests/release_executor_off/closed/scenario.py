"""OFF integration. Same fault matrix against a disk witness and real isolated Orders."""
from contextlib import closing
from dataclasses import asdict
import os
from pathlib import Path
import signal
import sys
import traceback

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import rehearse
from delivery import Hold, canonical, need
from journal import Journal
from orders import Orders, profile
from origin import Publisher, serve
from receiver import tick
from registration import register

BASE = "7e3c51deb8576b938490d35f24fb9cf8d479fdff"


def matrix(origin, runtime, install, snapshot):
    p = origin.policy
    with (p.state / "receiver.json").open("xb") as params:
        params.write(canonical({"profile": "orders-synthetic-off", "head": origin.head,
                                "pins": p.pins, "target": p.target, "checks": p.checks,
                                "previous": asdict(p.previous), "candidate": asdict(p.candidate)}))
        params.flush()
        os.fsync(params.fileno())
    with origin.sealed() as blob:
        try:
            os.pwrite(blob.fileno(), b"x", 0)
        except PermissionError:
            print("SEALED_WRITE_DENIED", flush=True)
        else:
            raise AssertionError("mutable archive")
        with serve(origin, blob) as reader:
            run_cases(origin, runtime, install, snapshot, reader)


def run_cases(origin, runtime, install, snapshot, reader):
    policy = origin.policy

    def invoke(expected, fault="", pending=None):
        pid = os.fork()
        if pid == 0:
            try:
                def activated():
                    if fault == "kill":
                        rehearse.kill()
                    elif fault == "revoke":
                        rehearse.issuer.atomic(origin.root / "revocations", revoked)
                    elif fault == "offline":
                        origin.fault("offline")

                try:
                    result = tick(policy.state, reader, runtime(activated), install)
                except Hold as exc:
                    result = str(exc)
                need(expected == result, f"expected {expected}, got {result}")
                os._exit(0)
            except BaseException:
                traceback.print_exc()
                os._exit(1)
        status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        need(status == (-signal.SIGKILL if expected == "KILLED" else 0), "TICK_EXIT")
        with closing(Journal(policy.state, policy.target)) as log:
            row = log.pending()
            need((row["phase"] if row else None) == pending, "PHASE")
            actual = policy.candidate if pending else log.active()
            need(runtime(None).observed() == (actual, True), "LIVE_IDENTITY")
        print("CLOSED_TICK", expected, fault or "-", flush=True)
        return snapshot()

    initial = snapshot()
    origin.offer(1, head=BASE)
    need(invoke("PROVENANCE", "head") == initial, "PROVENANCE_MUTATION")
    origin.offer(1)
    for mode, error in (("corrupt", "ARTIFACT_DIGEST"), ("disconnect", "NETWORK")):
        origin.fault(mode)
        need(invoke(error) == initial, "TRANSFER_MUTATION")
    origin.fault("")
    earlier = (origin.root / "revocations").read_bytes()
    origin.revoke(1)
    need(invoke("APPROVAL_REVOKED") == initial, "REVOKED_MUTATION")

    rehearse.issuer.atomic(origin.root / "revocations", earlier)
    need(invoke("REVOCATION_REPLAY") == initial, "STALE_REVOCATIONS")
    origin.offer(2)
    revoked = origin.snapshot(2)
    invoke("ROLLBACK_OK", "revoke")
    invoke("APPROVAL_REVOKED")
    origin.offer(3)
    invoke("ROLLBACK_OK", "offline")
    origin.fault("")
    origin.offer(4)
    invoke("KILLED", "kill", "SWITCHING")
    origin.fault("offline")
    restored = invoke("ROLLBACK_OK")
    origin.fault("")
    need(invoke("REPLAY") == restored, "REPLAY_MUTATION")
    origin.offer(5)
    active = invoke("COMMITTED")
    need(invoke("REPLAY") == active, "RESTART_MUTATION")
    with closing(Journal(policy.state, policy.target)) as log:
        rows = log.db.execute("SELECT sequence,phase FROM attempts ORDER BY sequence")
        need([tuple(r) for r in rows] == [(2, "ROLLED_BACK"), (3, "ROLLED_BACK"),
                                         (4, "ROLLED_BACK"), (5, "COMMITTED")]
             and log.active() == policy.candidate, "FINAL")
    print("CLOSED_PULL_OK rollback=3 committed=1 replay_denied=2", flush=True)


def exercise(lab, fixture, policy, probe, neighbors):
    head = sys.argv[3]
    import run as controller
    controller.public.git("merge-base", "--is-ancestor", BASE, head)
    origin = Publisher(fixture, policy, head)
    image = lab.images["orders-release-candidate"]
    lab.engine("image", "rm", image["tag"])
    need(not lab.engine("image", "ls", "-q", "--no-trunc", image["tag"]).strip()
         and image["id"].encode() not in lab.engine("image", "ls", "-aq", "--no-trunc").split(),
         "LOCAL_CANDIDATE_PRESENT")
    lab.stage_ok = None
    fingerprint = profile(lab)[1]
    init = lab.inspect("init")

    def runtime(activated):
        def checkpoint(command):
            probe(command)
            if activated and command == "up" and lab.images["orders"]["id"] == image["id"]:
                activated()
        return Orders(lab, policy, fingerprint, neighbors, checkpoint)

    def snapshot():
        need(lab.snapshot() == neighbors and lab.inspect("init") == init, "NEIGHBOR_RESTART")
        probe("up")
        return lab.inspect("orders")

    matrix(origin, runtime, lambda path: register(lab, policy, path), snapshot)
    print("CLOSED_ORDERS_ONLY_OK unchanged_id_and_started_at=db,portal,tabell,control,init same_session=ok")


if __name__ == "__main__":
    rehearse.main(exercise)
