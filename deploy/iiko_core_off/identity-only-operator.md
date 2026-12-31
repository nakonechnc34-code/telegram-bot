# Optional isolated one-shot operator bridge — OFF

**Not a service, not an installed live collector, not authority to connect.**
Use the physically verified #981 installation of #980 at
`98bbe136e4107a429cd9cd320f2fbf619b2acd04`. The two existing local images and
compose file stay unchanged. No new packages, public ingress, firewall changes,
proxy variables, live source writes, publication, consumer, schedule or restored
business database access. The relay is a short-lived host process. The collector
stays `network=none` and reuses exact #977 gate/TLS helpers and #920 auth/tree adapter; no network route is added.

## Separate metadata-only authority (max two requests)

Full [#977](../iiko_qualification_off/README.md) six-call report contract
is unchanged and remains HOLD. This stage uses only the official v2
authorization and organization tree endpoints; it selects one exact known
name/code and stages its stable department UUID, not sales or any report.
It documents uncertainty instead of claiming nonexistent full quota proof.
Before authenticated access, independently verify:
- Old deployment SHA, actual/desired 0/0, disconnected deployment, all
  **known** same-key callers fenced, no known in-flight request, old calls
  quiet for >=1h (official JWT lifetime). Owner confirms no known external
  consumers. Other unknown callers cannot be ruled out; owner specifically
  accepts that residual risk for the two bounded calls, not for wider use.
- Registered existing app and authorized company key, current active non-office
  local repository point card with exact stable key/name/code and frozen mapping;
  owner-authorized identity-tree scope. No invented provider UUID.
- Official [authorization](https://api.iiko.help/docs/concepts/authorization/)
  (appId/clientSecret/apiKey, iikoWeb settings Cloud API / API keys), and
  [quota policy](https://api.iiko.help/docs/concepts/rate-limits/) (shared per
  API key, windows usually 1–10 min, no 400/401/403 retry, 429 Retry-After).
  Available numeric capacity is unknown. Explicit bounded acceptance for
  one auth and one tree attempt only; no retry.
- Dedicated isolated gate identity/ACL and owner trusted native TTY. The
  evidence reviewer pins the original manifest and separate relay order.
  No fake/synthetic evidence values. Actual data and secrets never in repo.

Private manifest uses the exact #977 helper conventions shown in its README,
with **these differences**:
- mode=`single_point_identity_only`; no department or dates fields.
- cutover replaces all_callers_fenced/inflight_zero with true
  all_known_callers_fenced, known_inflight_zero, owner_no_known_external_callers,
  unknown_external_callers_not_ruled_out; max_inflight_seconds=3600.
- authority omits department; add identity_scope_verified=true. Original
  verified owner/app/card/mapping/fingerprint fields remain required.
- provider exact_paths=[/api/v2/access_token,/api/inventory/v2/organizations/tree],
  max_calls=2; quota_policy_verified=true, remaining_capacity_unknown=true.
  Conservative **local** gate pacing account_seconds=2, bucket_seconds=600,
  lease_seconds=60, ledger_limit=1000 (not provider-quota claims).
- consent additionally two_call_residual_risk_accepted=true.
- Private root manifest is named manifest.json in the tmpfs proof directory.
  All receipts are independently pinned, TTLs as #977 (checked <=5min,
  expiry <=10min), no stale proof, no reuse. Exact JSON keys in identity_only.py.

## Prepare zero-network fingerprint and private files

On a trusted native TTY, owner input only, no screen capture/agent observation.
Check no swap, actual `/dev/shm` tmpfs, Docker/Compose and exact image config
IDs in the previously verified installation. Stop if already running other
instances or if there is any evidence the dedicated ledger changed. New
`PROOF` directory directly under `/dev/shm`, mode 0700 owned by 10011:10011.
Generate random 64-hex ASCII binding without newline in `PROOF/binding`, mode
0600 UID10011. SHA256 is externally retained, never print the binding. Root
reviewer retains the exactly verified local image config ID as `COLLECTOR`.
No credentials in commands, arguments, env, log, clipboard or files.

```sh
docker run --rm -it --pull never --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges:true --user 10011:10011 --cpus 1 \
  --memory 512m --memory-swap 512m --pids-limit 64 --ulimit core=0:0 \
  --log-driver none --mount "type=bind,src=$PROOF,dst=/qualification" \
  --entrypoint python "$COLLECTOR" -I -B -c \
  'import sys; sys.path.insert(0,"/opt/core"); import qualifier; raise SystemExit(qualifier.main())' \
  --fingerprint /qualification/binding "$BINDING_SHA" /qualification/fingerprint.json
```

This only computes HMAC fingerprints, marker
`OWNER_FINGERPRINT_ONLY_NO_PROVIDER_NO_DATABASE`. Fingerprint, binding, private
manifest/receipt files remain only in the no-swap tmpfs. For each receipt use
container paths `/qualification/<name>.json` and exact SHA256. The CA file
may be the verified vendor/system trust PEM bundle, independently pinned at
`/qualification/provider-ca.pem`, root or 10011 owned, no group/world writes.
State directory is `/qualification/stage`, empty uid10011 mode0700. Do not
copy any of these to repository/logs or expose business values.

## Dedicated ledger and grant

Start ONLY the installed #980 private ledger (no collector) with verified
image/compose pin and external volumes. Confirm runtime read-only root,
network none, no ports, no other mounts, PG17.12 Unix-only peer HBA, true
cgroup limits, exact installed encrypted ledger identity, zero account/method/
attempt rows. Never connect to a restored application database. Independent
operator gets actual socket device/inode/UID from the collector's
`/run/postgresql/.s.PGSQL.5432` view, DB oid from dedicated ledger, and verifies
peer HBA/ident and role ACL. Root assembles gate receipt, including digest
of independent evidence, then all receipts and manifest per #977. Gate
socket tmpfs must not restart between that proof and execution.

ONLY after the independent reviewer and owner approval, privileged operator
provisions a single active account/revision/fingerprint row using #980 CI's
same exact INSERT shape (see `ci.py`, use verified local values, parameterized
or strict UUID/hex/integer literals) with the identity-only local limits listed above (2,600,60,1000), and four
auth/dictionary/metadata/olap buckets in one transaction on the dedicated empty ledger.
The latter two stay unused in this stage. No schema creation,
role changes, resets, clearing cooldown, additional grants or attempts.
Verify the committed one grant/four method rows/zero attempts exactly;
no values printed in shared chat. Preserve the ledger after any request.

Preflight BEFORE enabling relay, using the two bridge files verified by their
independent SHA256 pins and copied into a root-owned, non-writeable
`BRIDGE_DIR` containing private_tls_bridge.py and identity_only.py.
Collector is exact previously stored image CONFIG ID. The following
container command is shared between preflight and armed mode; owner input
is only for armed mode. Never mount restored source/application data or Docker
socket. Verify effective container config before start.

```sh
# Run with MODE=--preflight, no EGRESS mount at this stage.
docker run --rm -it --pull never --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges:true --user 10011:10011 --cpus 1 \
  --memory 512m --memory-swap 512m --pids-limit 64 --ulimit core=0:0 \
  --log-driver none --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m,mode=1777 \
  --mount "type=volume,src=wokker-iiko-off-socket,dst=/run/postgresql,readonly" \
  --mount "type=bind,src=$PROOF,dst=/qualification" \
  --mount "type=bind,src=$BRIDGE_DIR,dst=/bridge,readonly" \
  --entrypoint python "$COLLECTOR" -I -B /bridge/private_tls_bridge.py "$MODE" /qualification/manifest.json "$ARM_SHA"
```

Expect `PRIVATE_QUALIFICATION_LOCAL_GATE_OK_NO_PROVIDER`. No provider relay
started yet. Missing/failing proof => HOLD and stop the dedicated ledger,
retain evidence; no blind retries.

## Relay and one armed execution

The root reviewer obtains the official hostname IPv4 via DNS and
independently validates it as exact current official origin/public address.
Create new empty root-owned `EGRESS` directory directly under /dev/shm,
GID10011, mode0750. Create root-owned mode0600 (outside repo/shared logs)
independently reviewed relay order JSON with **only** keys:
`version=1`, `host="api-ru.iiko.services"`, `port=443`, `ipv4` (exact pinned
global public IPv4), `arm_sha256` (independently pinned manifest), `expires_at`
(UTC, <= manifest expiry and <=10min), `max_connections=2`.
Pin exact raw order SHA independently. The operator requires out-of-band
evidence that the key is allowed, and maintains the same root shell
responsible for cleanup. Use clean environment, no debug/keylogging:

```sh
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -I -B "$BRIDGE_DIR/private_tls_bridge.py" \
   --relay "$ORDER" "$ORDER_SHA" "$PROOF" "$EGRESS" &
relay_pid=$!
# Confirm PRIVATE_TLS_RELAY_READY before handoff; no business data output.
```

For armed execution ONLY, use the same preflight command with MODE=--armed,
plus `--mount "type=bind,src=$EGRESS,dst=/egress,readonly"` before entrypoint.
Owner re-enters the three existing credentials via native trusted TTY;
no password or token leaves it. The exact original gate verifies HMAC and durable claim/lease before each POST; the
identity-only boundary only allows auth/tree. The original adapter's strict
name+code match must yield a unique stable UUID; no report may be requested.
It retains standard HTTPS CA/SNI/hostname checks (not a TLS-terminating proxy).
The relay only forwards raw TLS bytes to one review-pinned numeric IP:443,
rechecks DNS membership at launch, drops root, admits only UID10011, at most
two sequential streams, each <=16s/4MiB per direction, batch <=70s after first,
no reconnect/retry logic. Any TCP/CA/HTTP/scope/quota uncertainty ends the run.
A failed attempt remains in durable ledger. No substitute IP/endpoint.

On completion or HOLD, terminate only the recorded relay PID if still
running, wait, remove only its known ephemeral UNIX socket/empty directory.
Check dedicated ledger final two complete attempt states and identity proof,
without printing HMAC, IDs, money or rows; record markers only. Stop/down
ONLY the dedicated installed ledger, leave actual admission volumes and
evidence intact. Confirm no running collector/relay. Identity proof is
`IDENTITY_ONLY_NOT_PUBLISHED` in no-swap tmpfs (success marker
`IDENTITY_ONLY_MATCH_STAGED_NO_REPORT`), not a Sales snapshot; retain
only for explicitly approved local review, then remove private transient files.
No expansion/production activation or replay. No separate login. The retained
nonempty ledger intentionally rejects #977 fresh-run preflight. A separately
reviewed continuation must preserve both attempt records and any cooldown;
never reset/truncate/replace this ledger to run #977.

Synthetic tests exercise exact PG17 gate auth/tree and TLS hostname/CA,
two streams/wrong peer/wrong destination; they cannot establish actual provider authority, quota, route,
actual installed Docker view or real qualification. First actual use needs
the operator's checks above and separately verified exact head.
