import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("off_gate", ROOT/"deploy/sales_pilot_off/candidate.py")
off = importlib.util.module_from_spec(spec)
spec.loader.exec_module(off)


def test_no_io_in_off_and_activation_modes(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("OFF and rejected commands must not start a process")
    monkeypatch.setattr(off.subprocess, "run", forbidden)
    assert off.gate([]) == 0
    for cmd in (["--staging"], ["--verify-off", "--start"], ["--dsn", "/socket"], ["--synthetic"]):
        assert off.gate(cmd) == 78


def test_complete_lock_is_accepted():
    trees = {"database", "deploy/vps13", "frontend", "middleware", "routes", "scripts",
             "tests/portal_stack", "tests/sales_portal_lab", "utils"}
    listing = "\n".join(f'{"040000 tree" if path in trees else "100644 blob"} {sha}\t{path}'
                        for path, sha in off.PINS.items())
    assert off.pinned(listing)
    assert not off.pinned(listing.replace(off.PINS["utils"], "0" * 40))


def test_reject_incomplete_duplicate_and_changed_source():
    row = "100644 blob %s\trequirements.txt" % off.PINS["requirements.txt"]
    assert not off.pinned(row)
    assert not off.pinned(row + "\n" + row)
    assert not off.pinned(row.replace("100644", "120000"))
    assert not off.pinned("")


def test_git_failure_is_hold(monkeypatch):
    def broken(*args, **kwargs):
        raise OSError()
    monkeypatch.setattr(off.subprocess, "run", broken)
    assert off.gate(["--verify-off"]) == 78
