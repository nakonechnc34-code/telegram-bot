"""One automatic pull tick for the synthetic profile, including startup reconciliation."""
from contextlib import closing
from dataclasses import replace
import fcntl
import hashlib
import os
from pathlib import Path
import selectors
import shutil
import subprocess as sp
import sys
import tempfile
import time

from delivery import Hold, Pull, dirfd, exact, fsync_dir, hex40, hex64, need, parse, read
from executor import Policy, authorize, execute
from journal import Journal, version


def download(reader, resource, dest, limit):
    # No inherited Docker, journal, signer or environment handles. Even a compromised
    # network worker only controls bounded bytes on a pipe, never a path or a tag.
    cmd = ["/usr/bin/setpriv", "--reuid=65533", "--regid=65533", "--clear-groups", "--no-new-privs",
           "--bounding-set=-all", "--inh-caps=-all", "--ambient-caps=-all",
           "/usr/bin/python3", "-I", str(reader / "client.py"), resource]
    deadline = time.monotonic() + 90
    digest = hashlib.sha256()
    with dest.open("xb") as out, selectors.DefaultSelector() as selector, sp.Popen(
            cmd, cwd="/", stdout=sp.PIPE, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}) as proc:
        try:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while True:
                left = deadline - time.monotonic()
                need(left > 0 and selector.select(left), "NETWORK")
                block = os.read(proc.stdout.fileno(), 1024**2)
                if not block:
                    break
                need(out.tell() + len(block) <= limit, "DOWNLOAD_LIMIT")
                digest.update(block)
                out.write(block)
            need(proc.wait(timeout=5) == 0 and out.tell(), "NETWORK")
            out.flush()
            os.fsync(out.fileno())
        except sp.TimeoutExpired:
            raise Hold("NETWORK") from None
        finally:
            if proc.poll() is None:
                proc.kill()
    return digest.hexdigest()


def unpack(raw, directory, *names):
    packet = parse(raw)
    exact(packet, names)
    for name in names:
        pair = packet[name]
        need(type(pair) is list and len(pair) == 2 and all(type(v) is str for v in pair)
             and len(pair[1]) == 128, "PACKET")
        try:
            sig = bytes.fromhex(pair[1])
        except ValueError:
            raise Hold("PACKET") from None
        (directory / (name + ".json")).write_bytes(pair[0].encode())
        (directory / (name + ".sig")).write_bytes(sig)


def verifier(p):
    return closing(Pull(p.inbox, p.trust, p.state, p.target, p.pins))


def refresh(p, reader, journal, *, recovery=False):
    # A cached, still live signed snapshot may only recover a pending attempt.
    # Never begin or commit a new switch offline.
    cache = p.state / "revocations.packet"
    with tempfile.TemporaryDirectory(dir=p.state) as tmp:
        tmp = Path(tmp)
        incoming = tmp / "packet"
        try:
            download(reader, "revocations", incoming, 256 * 1024)
            raw = incoming.read_bytes()
        except Hold as exc:
            if str(exc) != "NETWORK" or not recovery or not cache.exists():
                raise
            raw = cache.read_bytes()
            incoming = None
        unpack(raw, tmp, "revocations")
        with verifier(replace(p, inbox=tmp)) as pull:
            rev = pull.revocation(int(time.time()), journal)
            journal.check_current_revocation(rev)
        if incoming is not None:
            incoming.replace(cache)
            fsync_dir(p.state)
        for suffix in (".json", ".sig"):
            name = "revocations" + suffix
            (tmp / name).replace(p.inbox / name)


def parameters(state):
    fd = dirfd(state, private=True)
    try:
        values = parse(read(fd, "receiver.json", 4096))
    finally:
        os.close(fd)
    exact(values, ("profile", "head", "pins", "target", "previous", "candidate", "checks"))
    need(values["profile"] == "orders-synthetic-off" and hex40(values["head"])
         and hex64(values["checks"]), "OFF")
    return values["head"], Policy(state / "quarantine", state.parent / "trust", state, values["target"],
                                  values["pins"], version(values["previous"]), version(values["candidate"]),
                                  values["checks"])


def tick(state, reader, runtime, register):
    need(os.geteuid() == 0 and sys.flags.isolated and __debug__, "OFF")
    head, policy = parameters(state)
    with (policy.state / "receiver.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # SIGKILL skips TemporaryDirectory cleanup. Only this lock owns quarantine.
        quarantine = policy.inbox
        quarantine.mkdir(mode=0o700, exist_ok=True)
        os.close(dirfd(quarantine, private=True))
        for stale in quarantine.glob("pull-*"):
            shutil.rmtree(stale)
        with tempfile.TemporaryDirectory(dir=quarantine, prefix="pull-") as tmp:
            p = replace(policy, inbox=Path(tmp))
            with closing(Journal(p.state, p.target)) as log:
                pending = log.pending() is not None
                refresh(p, reader, log, recovery=pending)
            result = execute(p, runtime)
            if pending or result != "ACTIVE_OK":
                return result

            offer = p.inbox / "offer"
            download(reader, "offer", offer, 256 * 1024)
            unpack(offer.read_bytes(), p.inbox, "build", "approval", "provenance")
            with closing(Journal(p.state, p.target)) as log, verifier(p) as pull:
                _, wake = pull.signed("approval", "approver")
                claim = authorize(p, pull, log, wake)
                provenance, _ = pull.signed("provenance", "builder")
                need(provenance == {"schema": "orders-off/v1", "head": head, "build": claim.build_digest},
                     "PROVENANCE")
                need(claim.sequence > log.meta()["highest_seq"], "REPLAY")
                need(log.active() == p.previous, "STALE_BASE")
                archive = p.inbox / "artifact.bin"
                digest = download(reader, "sha256/" + claim.artifact_sha256, archive, claim.artifact_size)
                need(digest == claim.artifact_sha256 and archive.stat().st_size == claim.artifact_size,
                     "ARTIFACT_DIGEST")
                refresh(p, reader, log)
                need(authorize(p, pull, log, wake) == claim, "CHANGED")
                register(pull.stage(claim))
                refresh(p, reader, log)
            # #974 locks and rechecks pins, stream, running base and receipt independently.
            return execute(p, runtime, wake, refresh=lambda journal: refresh(p, reader, journal))
