"""Focused transaction boundary checks. No Engine or live keys."""
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rehearse import issuer, publish, execute, Policy, Journal, Version, need, Hold, sha, PAYLOAD, HERE


class Witness:
    def __init__(self, base, on_activation):
        self.actual = base
        self.on_activation = on_activation
        self.restored = 0

    def observed(self):
        return self.actual, True

    def activate(self, candidate):
        self.actual = candidate
        self.on_activation(self)

    def replace(self, previous, *, healthy):
        self.actual = previous
        self.restored += 1


def check(root):
    root.chmod(0o711)
    f = issuer.Fixture(root, PAYLOAD)
    issuer.atomic(f.code / "agent.py", (HERE / "agent.py").read_bytes())
    state = root / "private"
    state.mkdir(mode=0o700)
    base = Version(**issuer.INITIAL)
    candidate = Version("b" * 40, sha(b"config"), sha(b"fixture"))
    issuer.atomic(f.inbox / "artifact.bin", b"fixture")
    p = Policy(f.inbox, f.trust, state, issuer.TARGET, f.pins, base, candidate, sha(b"receipt"))
    Journal(state, p.target, initial=base).close()

    def revoke(_):
        now = int(time.time())
        f.rev(2, ids=["orders-off-1"], issued=now - 1, expires=now + 90)

    witness = Witness(base, revoke)
    need(execute(p, witness, publish(f, p, 1)) == "ROLLBACK_OK"
         and witness.actual == base and witness.restored == 1, "IN_FLIGHT_REVOCATION")

    def foreign(runtime):
        runtime.actual = Version("c" * 40, sha(b"foreign"), sha(b"unknown"))

    wake = publish(f, p, 3)
    now = int(time.time())
    f.rev(3, ids=["orders-off-1"], issued=now - 1, expires=now + 90)
    witness = Witness(base, foreign)
    for reason in ("UNKNOWN_RUNTIME", "MANUAL_RECONCILIATION"):
        try:
            execute(p, witness, wake)
        except Hold as exc:
            need(str(exc) == reason and witness.restored == 0, "NO_BLIND_RESTORE")
        else:
            raise AssertionError("foreign runtime accepted")
    with closing(Journal(state, p.target)) as log:
        need(log.pending()["phase"] == "HOLD" and log.active() == base, "UNKNOWN_HOLD")
    print("IN_FLIGHT_REVOCATION_AND_UNKNOWN_HOLD_OK")


if __name__ == "__main__":
    if sys.argv[1:] != ["--synthetic"] or os.geteuid() != 0 or not sys.flags.isolated:
        raise SystemExit("OFF")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as root:
        check(Path(root))
