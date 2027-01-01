# Bounded standing CORE revenue-only runtime OFF

This is the next service runner, not deployed. It follows #1059 and reuses
old exact #1050 grouped revenue, #1056 metrics contracts remain OFF and
#1058 stoplists is a future same-owner lane only. No real provider, VPS,
production DB mutation or live publication was performed.

## Service behavior

One owner-authorized standing read-only policy (max 2 hours and 1–12
batches, four exact paths each). One initial reviewed held16 release and
single session advisory lock over the service lifetime. No repeated native
approval per batch during that exact scope. The next batch waits for
max(180s old fast-network target, actual account and 4 method bucket
deadlines); existing 2/600/60/1000 admission retained. One grouped report
instead of 14 separate point reports. AUTH/TREE/META/OLAP sequential;
known provider 429/Retry-After or synchronous known 5xx permits at most
one new generation, old request IDs never reused; 400/401/403, uncertainty,
scope mismatch or malformed report stops. GateCore records actual attempts
before HTTP and completion after it. 429 server hold remains, local
backoff at least 1800s; indefinite hold not reset. No repeated auth on 401.
No unsafe production load test.

The private durable journal, exact root-read-only policy pin, deterministic
request UUIDs and exclusive session owner protect restarting work. Any
nonempty prior journal blocks restart: no automatic replay or reset.
Run only against exact current active roster and date pair today/yesterday;
policy expiry or midnight stops. A clean stop sets held=true in the same
locked account without changing immutable requests or cooldowns. An
uncertain/reserved failure is not cleaned; retain evidence and investigate.
The host supervisor must rehold/diagnose after unexpected worker crash.
Prior snapshots and all output private; UNKNOWN never becomes zero; no
Sales or other module publication, receipt metrics, stops or scheduler
outside the single standing owner. Token in memory only within batch;
existing local binding registry TTL300s and 600s bucket gap disallow
cross-phase token reuse without independent policy revision.

## Exact production prerequisites, not authorization

1. Fresh independent root scope proof from #1050 complete protected index
   chain and active local roster (14 actual; don't infer 18 Cloud orgs).
   Obtain one explicit standing user approval for bounded revenue-only
   window, max batches, no writes/publication and residual unknown caller
   risk; all known old/current other consumers fenced, exact roster stays
   frozen. No fabricated provider quota. Current policy expiration ≤2h.
2. Materialize read-only `core_automatic_plan_off.inspect_sql(commit)` with
   actual dedicated ledger only. The new `release_review_sql(commit, seed)`
   ends ROLLBACK and verifies exact same account/revision/fingerprint,
   prior16 hashes, all deadlines, exclusive lock; changes only held in
   rehearsal. Root must separately review exact SQL and authorize its
   actual one-time commit. This PR supplies no root apply executor.
3. Root policy assembler must pin actual reviewed release outcome and
   source/scope chain, verify exact existing Docker kit, current private
   CA and socket identity, create protected read-only policy. **Not
   implemented in this PR**; do not hand-create a production claim just
   to pass schema. Fields: version/mode, checked_at/expires_at,
   owner_reference, scope_sha256/network_index_sha256/reconciliation_index_sha256,
   account/revision/credential_fingerprint/company_fingerprint/binding_sha256,
   released_snapshot_sha256/prior_rows (exact 16 incl request UUIDs),
   cards/anchor, ca_path/ca_sha256, socket_dir/port/device/inode/socket_uid/
   database_oid, state_dir, provider_ipv4 (independently verified),
   limits/max_batches/max_calls_per_batch/exact_paths/network_target_seconds,
   and explicit booleans owner_standing_read_only_approved/
   all_known_other_callers_fenced/unknown_external_callers_accepted/
   roster_frozen/no_publication/no_metrics/no_stoplists/no_extra_history.
   Credential payload from already reconciled root vault only, UID 10011,
   read-only file; never copy/print or supply new credentials via env.
4. Existing exact isolated Debian collector image, root-owned pinned code
   mounts (/opt/core,/network,/diagnostic,/bridge,/runtime), network none,
   UID/GID 10011, read-only rootfs, cap-drop ALL, no-new-privileges,
   no public ports/logging secrets, existing private socket volume
   read-only, root-protected UID10011 0700 new persistent state directory
   on LUKS2 bind to /runtime-state. Read-only exact policy bind to
   /qualification/runtime-policy.json and credential bind to
   /reconciled/credentials.json. Exact CA and code pins separately
   reviewed. No broad protected volume mount.
5. The same bounded root-supervised relay, from exact pinned script:
   `python3 -I -B core_standing_relay.py --serve PRIVATE_TLS_BRIDGE POLICY_FILE POLICY_SHA EGRESS_DIR`.
   EGRESS_DIR new /dev/shm root:10011 0750 directory, bound socket
   read-only directory into container /egress. Relay verifies exact
   official DNS-selected IPv4, max 4 TLS streams per 70s window,
   max_batches×4 total, same UID only, drops privileges; no direct
   collector networking or alternate host. On upstream error relay
   stops, not retry. Root supervisor must stop relay at worker exit.
6. One explicitly approved service launch, exact current collector:
   `python3 -I -B /runtime/core_automatic_runtime_off.py --serve /qualification/runtime-policy.json POLICY_SHA`
   no default startup. The runtime keeps one owner lock and checks
   exact policy and private ledger at every request. It has no provider
   access without the separately authorized root relay. At stop inspect
   exact ledger and protected journal; unknown remains HOLD.
   
The production policy assembler/release operator, actual host readiness,
actual standing approval and staging verification remain separate gates.
CI uses pinned old parser and actual disposable PG17.12 Unix socket
with local closed synthetic TLS, no real provider or secrets.
