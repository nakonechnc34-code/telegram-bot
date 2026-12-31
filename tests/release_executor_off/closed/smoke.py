"""Focused local check: root inside disposable --network none container, no Docker socket."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scenario import Publisher, matrix, rehearse
from delivery import need, sha
from journal import Journal, SyntheticRuntime, Version
from rehearse import issuer, PAYLOAD, Policy


def check(root):
    root.chmod(0o711)
    f = issuer.Fixture(root, PAYLOAD)
    issuer.atomic(f.code / "agent.py", (rehearse.HERE / "agent.py").read_bytes())
    state = root / "private"
    state.mkdir(mode=0o700)
    previous = Version("b" * 40, sha(b"base"), sha(b"old"))
    data = os.urandom(256 * 1024)
    issuer.atomic(f.inbox / "artifact.bin", data)
    candidate = Version(PAYLOAD, sha(b"config"), sha(data))
    policy = Policy(f.inbox, f.trust, state, issuer.TARGET, f.pins, previous, candidate, sha(b"checks"))
    Journal(state, policy.target, initial=previous).close()
    witness = SyntheticRuntime(state).path
    SyntheticRuntime(state).replace(previous, healthy=True)

    class Runtime(SyntheticRuntime):
        def activate(self, version):
            self.replace(version, healthy=True)
            self.after()

    def runtime(after):
        obj = Runtime(state)
        obj.after = after
        return obj

    matrix(Publisher(f, policy, "a" * 40), runtime,
           lambda path: need(path.read_bytes() == data, "BYTES"), lambda: witness.stat().st_mtime_ns)


if __name__ == "__main__":
    if sys.argv[1:] != ["--synthetic"] or os.geteuid() != 0 or not sys.flags.isolated:
        raise SystemExit("OFF")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as root:
        check(Path(root))
