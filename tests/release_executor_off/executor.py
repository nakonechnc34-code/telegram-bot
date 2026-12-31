"""OFF. One privileged operation on a locally registered, tested Orders pair."""
from contextlib import closing
from dataclasses import dataclass
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "release_delivery_off"))
from delivery import Pull, need, parse, hex64, dirfd
from journal import Journal, Version, version


@dataclass(frozen=True)
class Policy:
    # Private supervisor configuration. No field comes from the wake message.
    inbox: Path
    trust: Path
    state: Path
    target: str
    pins: dict
    previous: Version
    candidate: Version
    checks: str


def authorize(policy, pull, journal, wake):
    claim = pull.claims(int(time.time()), journal)
    need(hex64(wake) and wake == claim.approval_digest, "WAKE")
    need(Version(claim.base_sha, claim.base_config_id, claim.base_artifact_sha256)
         == policy.previous, "BASE_PIN")
    need(Version(claim.source_sha, claim.config_id, claim.artifact_sha256)
         == policy.candidate, "BUILD_PIN")
    build, digest = pull.signed("build", "builder")
    need(digest == claim.build_digest and build["profile_checks_sha256"] == policy.checks,
         "CANARY_PIN")
    return claim


def recover(policy, pull, journal, runtime):
    """No new approval needed to restore only the original, non-revoked base."""
    journal.check_current_revocation(pull.revocation(int(time.time()), journal))
    row = journal.pending()
    active = journal.active()
    need(active in (policy.previous, policy.candidate), "ACTIVE_PIN")
    if row is not None:
        need(row["phase"] != "HOLD", "MANUAL_RECONCILIATION")
        need(active == version(parse(row["previous"])) == policy.previous
             and version(parse(row["candidate"])) == policy.candidate, "JOURNAL_PIN")
        # #973 covers the candidate (even if it is healthy), PREPARED and
        # committed states. Docker also leaves a stopped/created previous
        # container between stop and recreate, including during rollback.
        actual, healthy = runtime.observed()
        if actual == active and not healthy and row["phase"] in ("SWITCHING", "ROLLBACK_PENDING"):
            journal.mark(row, "ROLLBACK_PENDING")
            runtime.replace(active, healthy=True)
    return journal.reconcile(runtime)


def execute(policy, runtime, wake=None, *, refresh=None):
    """Startup recovery or one digest only. No RPC, executable CLI or Docker arguments."""
    need(os.geteuid() == 0 and sys.flags.isolated and __debug__, "EXECUTOR_MODE")
    os.close(dirfd(policy.state, private=True))
    with closing(Journal(policy.state, policy.target)) as journal, closing(Pull(
            policy.inbox, policy.trust, policy.state, policy.target, policy.pins)) as pull:
        result = recover(policy, pull, journal, runtime)
        if wake is None or result != "ACTIVE_OK":
            return result
        claim = authorize(policy, pull, journal, wake)
        need(claim.sequence > journal.meta()["highest_seq"], "REPLAY")
        need(journal.active() == policy.previous, "STALE_BASE")
        pull.stage(claim)
        journal.prepare(claim, runtime)
        try:
            pull.check_staged(claim)
            if refresh is not None:
                refresh(journal)
            need(authorize(policy, pull, journal, wake) == claim, "CHANGED")
            _, candidate = journal.begin_switch(claim, runtime)
            runtime.activate(candidate)
            pull.check_staged(claim)
            if refresh is not None:
                refresh(journal)
            need(authorize(policy, pull, journal, wake) == claim, "CHANGED")
            journal.commit(claim, runtime)
        except Exception:
            # Never undo a committed transaction on an ambiguous SQLite error.
            # A failed rollback remains pending, blocking any new activation.
            if journal.pending() is not None:
                return recover(policy, pull, journal, runtime)
            raise
        return "COMMITTED"
