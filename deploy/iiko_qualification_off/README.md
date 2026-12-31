# iiko Collector • one-point qualification, OFF

This is **not the scheduler, not a production image and not a Sales launch**.
The existing #914/#920 fixture entrypoints are unchanged and remain OFF.
This optional operator contract reuses the exact #920 source at
e919b11975d5d0a14e2d9f26c08bc4ac566765cb, its original
iiko_sales.fetch_card_sales_range, #920 conversion, #914 normalization, and
existing access.iiko_request → sales_boundary → GateCore.claim/finish.
No automatic DDL, no publication, no consumers, no Telegram, no writes to the
restored business database. Only the dedicated admission ledger and a private
temporary normalized source candidate are writable during a separately
approved actual run.

## Actual authority: HOLD until independent evidence is available

The real application cannot be started merely because one host says 0/0:
- On the old host independently attest the exact stopped deployment SHA,
  observed AND desired replicas zero, GitHub deployment disconnected, and no
  manual/legacy Sales/rating/roster/stop-list or other executions sharing the
  company key. Independently audit all apps/hosts/POS integrations using this
  key; disable every competing caller or reject. Verify old all in-flight
  calls completed from provider/worker/admission evidence; don't infer this
  from an empty local process list. Wait the independently verified maximum
  remaining request/token lifetime (at least 300 s) and fence every caller
  through expiry. No old-source call or automatic rollback while the new
  admission owner can still call.
- Verify the legal company key owner, registered existing Sales app, its
  appId/clientSecret/apiKey and permission for exact reporting APIs and exact
  department UUID. One company key is NOT a complete v2 credential bundle.
  Official iiko announcement confirms migration to registered application
  authorization (https://iiko.ru/news/perehod-na-novuyu-shemu-avtorizaczii-v-api/).
  The public source adapter uses https://api-ru.iiko.services; authoritative
  live endpoint/tenant scope and actual provider quota were NOT independently
  obtainable through public documentation here; verify in official provider
  documentation and owner registry before any credential entry. Require
  provider-agreed six exact POST reads including three OLAPs for the one
  approved point and two Moscow business dates; never infer quotas from
  synthetic tests. A cooldown longer than the original 3-second pre-claim
  wait stops the run, not an excuse to lower limits.
- Independently qualify active, non-office point/card + exact stable provider
  department UUID, mapping SHA from original #920 mapping_digest(), account
  and immutable revision. Freeze mapping and authority changes through the
  short consent window. The actual provider tree must yield the same stable
  department ID; name/code fallback is not accepted by this perimeter.
- Independent human/operator review produces the four private receipts
  listed below from real provider/host/mapping/gate records and the final
  one-shot owner consent. Each receipt carries a digest of its independent
  evidence. The code only verifies byte identity, consistency and freshness;
  it cannot attest an external service from invented booleans. **Do not
  fabricate or self-assert evidence or use a manifest as permission.** Final
  SHA must be pinned independently by the reviewing operator. Owner needs a
  direct trusted native TTY with no screen recording or agent observation
  during credential entry. No chat/screenshot/clipboard/command-line/env
  passwords or application secrets.

## Dedicated gate, prepared manually before execution

Use a *new separate* persistent, access-controlled PG17 cluster and fixed DB
wokker_iiko_qualification, not the protected restored database, old Supabase,
or a shared source. Unix socket only, listen_addresses empty, peer HBA for
a dedicated nonroot OS service identity mapping solely to the existing
wokker_iiko_gate_runtime login; NOLOGIN owner wokker_iiko_gate_owner. No
password, superuser, role membership, role/database creation, replication,
BYPASSRLS, public application tables/functions, public schema privileges,
CREATE/TEMP. No other callers. Validate peer and dedicated-cluster evidence
independently, match socket device/inode/UID, DB oid, port/dir, PostgreSQL 17 version.
The privileged operator confirms unix_socket_directories and peer HBA; runtime
uses the exact pinned socket + Unix backend identity, without granting broad
pg_read_all_settings to the application role. Socket must not be a symlink. Existing exact
docs/sql/iiko-shared-admission-review-only.sql from #920 is REVIEW ONLY:
apply to the *new* dedicated database only after separate owner approval,
not as startup DDL. It includes strict role ACL/RLS and exactly three
admission tables. Provision ONE active grant (account/revision, fingerprint,
owner_verified/shared_verified=true; strict credential bundle mode) and
only four method buckets auth/dictionary/metadata/olap, no retained attempt
records. Limits use independently verified provider values, ledger cap=1000.
Do not reset, truncate, clear lease or cooldown, change grants or reuse a
previous run. The same one-account gate must remain durable across failures. One session advisory lock covers the full logical batch; no second local qualification can acquire it, and every physical permit rechecks it. At stage time the exact six completed ledger entries and released active account are rechecked.
The synthetic CI provisions only disposable PG17 via its fixture superuser;
that fixture's local auth is not proof of actual peer-HBA authority.

## Source and runtime preparation

Prepare exact public source on trusted host, no secrets or business material
in repo. Fetch the exact #920 pin; use a clean checkout of this PR's
independently verified final SHA. Prepare is source-only:
- python deploy/iiko_qualification_off/prepare.py --runtime EXACT_SHA /absolute/new/private/context
- Python 3.11 linux/amd64, install only the exact hash-pinned requirements.txt
  from the generated stage, after independently verifying dependency supply.
- In generated context, python qualifier.py returns OFF with no DB or network
  call. Unknown flags return HOLD. No compose/ingress/service installation.
- Private files owner=current dedicated OS user, mode 0600 or 0400, canonical
  absolute paths, no links. Local state_dir mode 0700, empty, tmpfs, no swap;
  process core dumps disabled. It is intentionally not business persistence.
  No ambient PG*, IIKO*, WOKKER_IIKO*, proxy or SSL key logging variables.
  Egress only the verified official HTTPS host; no listen/public port.

For owner provisioning only, generate a random 64-hex-character binding
secret in a private file (no newline; never print it). Its exact SHA256 is
independently pinned, distinct from the actual credential hashes. On a
trusted native TTY without observation, execute in the generated context
with clean environment:
    python qualifier.py --fingerprint /private/binding-file BINDING_SHA /private/new-fingerprint.json
This only saves HMAC credential_fingerprint, company_fingerprint and binding
SHA in mode0600 owner-private file; no actual credential is stored or printed,
no network or DB. The independent reviewer uses this to provision the single
gate grant and independently bind the owner/authority receipt; it does not
prove the credential is allowed. Existing separately attested HMAC receipt may
be used instead, if the exact binding and credential scope match.

## Private manifest shape (all examples placeholders; never put actual values in Git)

Exact root manifest keys:
- version=1, mode=single_point_two_dates_stage_only, account and revision UUIDs.
- card={key,name,code,digest}; digest original mapping_digest; department UUID.
- dates=[yesterday,today] Moscow ISO dates, expires_at UTC ISO.
- cutover, authority, provider, gate, consent: each {path,sha256} independent
  mode0600 JSON receipt. binding={path,sha256} private exact random binding.
- state_dir absolute empty private tmpfs directory.

All five receipts have checked_at, expires_at, account, revision; exact
same UUIDs, checked within 5 minutes, expiry <=10 minutes after its check,
manifest expiry <= each receipt expiry. Additional keys:
- cutover: legacy_deploy_sha (40 hex), replica_actual=0, replica_desired=0,
  integration_disconnected=true, all_callers_fenced=true, inflight_zero=true,
  quiet_since UTC, max_inflight_seconds (independently verified, 300–3600),
  fence_until UTC, evidence_sha256.
- authority: mapping, department, mapping_frozen=true, active_not_office=true,
  company_owner=true, app_authorized=true, credential_fingerprint,
  company_fingerprint, binding_sha256, evidence_sha256.
- provider: origin (exact fixed HTTPS), official_source_verified=true,
  exact_paths in order /api/v2/access_token, /api/inventory/v2/organizations/tree,
  /api/reporting/v1/olap/columns/get, and /api/reporting/v1/olap/get three times;
  max_calls=6, account_seconds, bucket_seconds, lease_seconds, ledger_limit=1000,
  ca_path (canonical PEM bundle, verified file owner/no group/world write),
  ca_sha256, evidence_sha256.
- gate: dedicated_cluster=true, peer_only=true, no_tcp=true,
  database=wokker_iiko_qualification, socket_dir, port, device, inode,
  owner_uid, database_oid, evidence_sha256.
- consent: cutover_sha,authority_sha,provider_sha,gate_sha (exact four receipt
  digests), one_shot=true, approved=true, trusted_tty=true, no_screen_recording=true.

After independent evidence and explicit one-time consent, qualified operator
executes in new context with clean environment and direct native TTY:
    python qualifier.py --armed /private/manifest.json EXTERNALLY_REVIEWED_SHA
Before credential prompt: exact proof and read-only local gate/ACL/identity
checks. Then owner types appId/clientSecret/apiKey hidden directly. The
binding HMACs must match the independent receipt and DB grant. Every request
rechecks pinned receipts/freshness, day, scope, exact order, exact date and
department filters, durable permit and grant before transport. Standard
hostname/CA TLS required; no proxy, redirect, alternate URL, credential env,
fallback or repeated POST. First uncertain outcome stays held, 429 records
original Retry-After in GateCore, no retry/reschedule; exact metadata
fallback/unknown metrics rejected. Full successful six responses normalized
and staged once into mode0600 candidate.json only, tagged
STAGED_ONLY_NOT_PUBLISHED; no raw tree, access token or provider payload.
Output only generic phases/candidate digest. The stage is valid only after
QUALIFICATION_STAGED_ONLY plus successful exit and independent ledger check;
an error stops, records remain, no replay. Expiry or crossing Moscow midnight
stops. No automatic release/GC. Inspect aggregate proof in private environment;
separate consent, full source/publish parity and production kernel grant
still required before expanding to all points, connecting Sales or scheduling.

## Current release boundary

This draft covers synthetic successful and negative acquisition via actual
PG17 gate and exact hostname-verified local HTTPS. It does NOT prove the
provider/tenant credentials, real external network/CA, live exact quota,
provider authorization or current host quiescence. It does not activate the
#914 fixture-only kernel or publish real data. Real VPS/production/Amvera
actions and all other callers remain outside scope. Do not start a second
collector while this proof/lease can be active. A fresh consent and actual
independent records are mandatory for any real qualification.
