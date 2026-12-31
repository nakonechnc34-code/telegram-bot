# OFF: automated release transaction after an approved exact SHA

This is a **synthetic CI-only rehearsal**, not VPS deployment. Existing main/Amvera workflows are unchanged. No production workflow, deployment secret, runner enrolment, webhook, public/SSH port, real credential, source DB or host is configured. Depends on exact #971 b805edba6a035dcbc7f70069ed00ac42e1740162 and verified #963 private SOURCE_BUILD_ONLY receipt. Prior #951/#962 proved closed Sales-only replace/rollback; #971 provides actual private three-module reader fixture. No repeated Sales benchmark.

## What runs automatically in the isolated CI Engine

1. Exact base/candidate git SHA and ancestry; review literal synthetic Orders-only payload. Unknown paths, shared/multi-module changes, delete/rename, stale base or malformed payload → HOLD. This intentionally does **not** guess arbitrary production dependency ownership. Candidate changes only the synthetic Orders image source marker; no business/permission change.
2. Build baseline and candidate from verified local runtime, record distinct immutable image config IDs, exact source SHA256, exact version and role label/file. A separate staging reader + separate probe container (private AF_UNIX, no DB credentials for probe, no public/network access) verifies candidate actual five Orders read actions, role/foreign scope deny and write denial. The active containers and central sessions remain unchanged.
3. Exclusive lock and exact staged receipt with base/version/config/source comparison. Stop/recreate/start **only Orders** using Compose `--no-deps --no-build --pull never`. Validate confinement before start, runtime health+version and actual authenticated HTTP parity, current Control/Tabell responses with unchanged sibling IDs/start times. Commit private active receipt atomically only after all checks pass. Simulate an actual post-start crash after successful stage; automatically roll back to prior exact image, health/version and HTTP parity. Retry successful update, duplicate delivery is NOOP.
4. Clean up only the fresh random synthetic project, staged containers/volume and local overlay image tags. No public artifacts or real data.

```bash
sudo unshare --net -- python3 -I tests/module_release_off/run.py --synthetic <private-963-state> <exact-commit>
```

This command is only for a separate disposable test Engine matching Debian Docker26.1.5+dfsg1 / Compose2.26.1-4 with checked exact public source objects. CI privileged nested-engine harness is never for VPS. A staged local build receipt is **not** an authorization token or portable signed artifact. Recovery after host/power loss during transaction, persistent journal and startup reconciliation are not yet proven.

## Real automatic deployment (HOLD, next separately approved phase)

- Existing approved main/Amvera flow stays intact; no second auto-deploy from main by default. After a planned cutover, use exact approved merge SHA from a protected release event/branch/environment, with independent authorized release decision (not merely any CI success or arbitrary PR). Review the changed module dependency closure; shared or multi-module changes require coordinated release, migration/backup plans and explicit approval.
- A build-only GitHub workflow verifies exact SHA, locks inputs and performs profile tests, publishes reviewed immutable per-module artifact/config digests and provenance; only then a separately authorized release manifest may be delivered. Failure/revocation must not publish/activate. No secrets in artifact, logs or repo.
- One-time owner-approved provisioning on VPS: minimal local deploy agent + trusted release public key, immutable pinned verification, approved channel and least privilege; pull-only authorized manifest/channel without opening unauthenticated webhook or granting broad GitHub tokens. Do not enrol a GitHub runner with access to VPS/production data. Actual artifact delivery/authentication remains HOLD (the prior private Actions archive required account access; no invented relay).
- With that channel verified, the operator tracks last accepted version, journal, retired rollback reference and monotonic/single-use approval; on each approved manifest one service update with health/version/real HTTP acceptance and exact automatic rollback. No manual command per normal release. Initial setup, release policy/security and persistent crash recovery require separate approval and genuine VPS verification; never connect real DB or modules using this synthetic recipe.
