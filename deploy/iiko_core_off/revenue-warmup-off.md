# CORE four-call revenue rehearsal · OFF

## Why not the six-request qualifier right now

The deployed dedicated grant uses account/bucket/lease/ledger limits 2/600/60/1000.
The existing #977 complete qualifier needs AUTH, TREE, columns and **three OLAP**
calls within 70 seconds; the three OLAP calls share one 600-second bucket.
Do not reset, weaken or bypass cooldown to force it to run. The next smaller
qualification is one synthetic AUTH, TREE, SALES columns and one OLAP for one
independently mapped active non-office restaurant and two current Moscow dates.
Exactly these four distinct buckets, no retries or fallback, no recurring worker.
The result is hourly/payment-group revenue only: checks and discounts remain unknown.

## What this draft verifies

Uses exact #977 UnixStore/Boundary + #920 admission engine and actual local
hostname-verified TLS, a disposable peer-restricted PostgreSQL 17.12 fixture
and synthetic credentials. One fixed fixture account and revision; no ordinary
CLI activation: executing revenue_warmup_fixture.py only prints OFF. A reconciled
fixture begins with six pinned attempt row hashes (four older, two diagnostic).
It verifies the same canonical PostgreSQL snapshot digest before adding any
requests, preserves all old rows, and requires four distinct ordered complete
attempts, one shared batch lock, exact credential fingerprints, exact department
UUID/date filter and scope. No token stored or exported. An empty date, scope
mismatch, uncertain claim, cooldown, competing collector, 429 or stale proof is
a HOLD. No notification or publication.

Version is a private tmpfs atomic content-digest filename, no overwrite and no
current pointer; rows use the #914 canonical normalizer with null receipt
metrics. Format CORE_REVENUE_WARMUP_FIXTURE_PRIVATE_V1_NOT_PUBLISHABLE must
never be accepted by a normal Sales reader or treated as complete observation.
This is not live business data, historical completeness or a sizing benchmark.
No real database or provider calls, grants, production data, deployment or
main merge.

## Real VPS next, separately approved (not implemented)

1. Same-account authority bridge must apply and independently inspect exact
   old+new evidence (not rollback-review receipt); old four rows and two
   diagnostic rows remain immutable; preserve all account/bucket times and
   actual ACLs, credentials HMACs/revision. Root pin independently written
   actual APPLIED grant receipt and canonical post-apply full ledger snapshot.
2. Confirm one exact restaurant key/name/code and iiko Department UUID;
   18 organizations count is not exact cafe mapping or reporting permission.
   Require a short-lived source grant with four-call exact payload, expiry,
   cutover/fence proof, scope, CA, gate identity and consent.
3. Build reviewed **new** production arm parser and one-shot host bridge that
   authenticates those pins, uses UID10011 and dedicated no-TCP gate with
   one connection/one claim/one path, no secrets in argv/env/output, verified
   root-only candidate; remove no-network fixture path on real host. Run
   only with valid cooldown; no provider calls on preflight HOLD. Existing
   #980 physical image stays OFF. Avoid arbitrary real receipt inputs into
   this fixture or treating synthetic booleans as host/provider proof.
4. Stage protected durable version store with scoped ACL/retention, independently
   review mapping, freshness and exact rows; only then design separately
   admitted quota-aware independent metric reads across long cooldowns
   (no token retention across sessions, no duplicate collectors). Full
   publication and scheduler remain HOLD until independent metrics and
   certified last-good provenance pass. Do not feed consumer from this partial
   phase, regenerate or overwrite current Sales or historical rows.
