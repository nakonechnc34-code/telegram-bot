# OFF · owner-only private current Sales reader

This is a registered **new, explicitly scoped private read path**, not a
full WOKKER dashboard or a public route. No automatic app registration,
new login, provider, Telegram, migration, worker, public ingress or
production deployment. The existing central issuer remains the only
issuer; this module mounts on the already independently qualified
central gateway and uses its actual session, staff, Sales and current
directory predicates before AND after private IPC. Browser body is
exactly {} (no caller-supplied key, day, scope, user or company). Canonical
HTTPS/private Unix boundary is unchanged from #963/#969; client-supplied
Authorization/X-Wokker/Forwarded and foreign origin are rejected.
Only the one independently approved owner and one exact active,
non-office directory key for today/yesterday MSK. No role expansion.

Endpoint: POST /api/portal/closed/sales-current. It returns bounded
turnover/check/discount/channel data and completed-hour state only on
that fixed scope. The original full /api/portal/sales/overview, plan,
rating, desktop, history, import/write/exports and UI are NOT replaced
or fabricated from this projection. No unsupported endpoint registered.
#975 already verified the full original mobile/desktop browser flow
on a different synthetic dataset; a later independently reviewed DTO
integration and real mobile parity gate must connect this narrow current
read to the actual portal UI. Do not send this pilot JSON to the full
dashboard or call it full working Sales.

## Separate qualification before the actual mode

The scoped reader uses the exact #1002 core key validator and pure
normalizer/calculation, never its fixture-only enable flags. Its plain
peer LOGIN has SELECT only on one security-barrier view in a NEW separate
qualified PostgreSQL 17.12 projection. No raw Sales/imports, provider
ledger/credentials, central auth/session storage, base projection
tables, or other database CONNECT. No password. Fixed Unix peer mapping
of actual UID10002 has to be independently provisioned/verified. No
startup DDL or role grant, not allowed on the migrated/restored application
database. The SQL in projection.sql is reviewed separately; it creates
only the narrow read boundary in one fresh candidate DB. There is no
binding insert, production migration or automatic activation.

The live publisher and actual current source are NOT supplied by this PR.
#982 remains synthetic; #987's staged closed-date pair is not current.
After independently verified current iiko identity/single collector,
source cutoff/revision and exact immutable publication approval, the
real publisher must write actual complete qualified receipt/provenance
into the fresh projection, using exact #1002 C-collation keys also on the
provenance columns. Independently review actual authoritative directory
key/map and complete current pair. Do not relabel fixture/legacy/file
archive as certified. The new reader does not import provider/publisher.
The synthetic source class is pinned to DB wokker_iiko_kernel_fixture,
and NEVER returns live/last_good/completed_hours metrics; the results
are separate rehearsal fields. Actual class requires a distinct real
qualified projection DB wokker_iiko_kernel_private, an independent
actual source proof and approval, actual receipt links, and exact
authorized external binding. Runtime cannot certify self-declared
operator attestations or turn an existing synthetic receipt into a real
source proof.

Create exactly one active reviewed binding row in the new dedicated
projection through a separately approved privileged provisioning
transaction, with source kind, exact company and source-proof digests,
account/revision/map/stable department, exact observation candidate,
original arm/ledger/approval/gate pins, source observed time and
short lease. View joins the actual #982 qualified_current and receipt,
including exact observation/content provenance, active approved
scope and source finished time. Reader independently rechecks the approved view definition hash/NOLOGIN owner/security barrier, every
pin, both immutable row digests/generations, no missing metrics, current
MSK dates, DB identity/role/ACL and read-only RR transaction. Any drift,
missing row, wrong source receipt, old date, expired binding, unsafe DB,
or role revocation HOLD/503; no provider fallback and no fabricated zero.
Current freshness derives from the #914 view and 10-minute maximum,
stale/refreshing only explicitly labelled last-good (no live) in actual
mode. Synthetic mode stays rehearsal even when fixture state is fresh.

Two independent root-pinned canonical JSON files (never Git, chat, logs):
- Reader object format PRIVATE_CURRENT_READER_V1; exact fields
  source_kind, company_binding_sha256, source_proof_sha256,
  ipc_key_sha256, projection_view_sha256, account, revision, restaurant, mapping, department,
  candidate_sha256, arm_sha256, ledger_sha256, approval_sha256,
  gate_sha256, source_observed_at, dates, expires_at, day_pins, channels,
  database, database_oid, socket_dir, port, device, inode, owner_uid.
  day_pins maps each exact MSK date to digest, generation and
  content_candidate_sha256; channels from independently verified channel
  mapping (unknown labels stay unallocated). Database name is profile
  fixed, socket_dir=/run/postgresql, port and socket identity verified
  on the actual mounted volume. Return expected reader raw SHA from the
  independent review; bind its value in the projection row.
- Reader also receives the independently pinned source receipt raw bytes
  at /bindings/source.json; exact format ACTUAL_CURRENT_SOURCE_RECEIPT_V1
  (or SYNTHETIC_CURRENT_SOURCE_RECEIPT_V1 for fixture). The receipt must
  repeat source_kind, company_binding_sha256, account/revision/restaurant/
  mapping/department, candidate/arm/ledger/approval/gate SHA256,
  source_observed_at, dates; additionally qualifier_sha (40 hex),
  source_finished_at, source_evidence_sha256, and the booleans
  actual_scope_verified, actual_single_collector_verified,
  actual_cutoff_verified, actual_publication_approved. All four must be
  true for independently verified actual proof and false for synthetic.
  Verify actual source evidence, not the booleans generated from a local
  fixture. Runtime compares qualifier and finish time to actual projection
  receipt. No source receipt means HOLD.
- Portal object format PRIVATE_CURRENT_PORTAL_V1; exact fields
  principal, restaurant, reader_sha256, company_binding_sha256,
  owner_authority_sha256, source_proof_sha256, ipc_key_sha256,
  source_kind, dates, expires_at. Current owner-authority receipt must
  be independently reviewed (not restored role or visible menu alone).
  One independently reviewed same-company digest binds current portal
  owner/company to this iiko account/revision/map/department; a company
  mismatch or different reader/projection fails closed. Source proof,
  date and expiry match the reader. Portal never receives raw database
  credentials for projection, and reader never gets auth identity,
  password verifier or cookie (only fixed scope and proof pins).
- Portal also receives the independent owner receipt at /bindings/authority.json:
  format ACTUAL_CURRENT_OWNER_RECEIPT_V1 (or SYNTHETIC_CURRENT_OWNER_RECEIPT_V1),
  principal, company_binding_sha256, source_kind, checked_at, expires_at,
  issuer_evidence_sha256, actual_current_owner_verified,
  actual_sales_permission_verified, native_session_required=true.
  Actual booleans require verified facts; fixture booleans are false.
  Its independently approved SHA, principal/company and validity window
  must match the portal binding. Native server session and scope are still
  checked on every route before/after IPC.

Manifest lease <=30 min; process may persist independently but claims no
renewal or background publication. At expiry/midnight fail closed; a new
approved binding is needed for additional source generation or date pair.
Files read-only root:11002 mode0440 (owner-readable restrictive variants
also accepted), no symlinks. One separate ephemeral private 64-hex ASCII
IPC key, root:11002 mode0440, independently SHA-pinned in both manifests.
UID10003 portal / UID10002 reader, dedicated private Unix socket volume,
HMAC request and response, bounded fresh unique nonce, no browser token
crosses IPC. Persistent kernel/reader data and the central session
compartment remain in their separately qualified storage; no bind of
restored business DB, no Docker socket inside containers.

## Minimal reader preparation (public exact sources only)

Do not run before the preceding positive independent gates. Reuse local
#963 verified official Python image config ID and its previously verified
psycopg2-binary 2.9.13 wheel (the exact same hash as #980). No token/registry
pull, no pip to internet on isolated build. New private checkout only:

    git init -q private-current-source
    cd private-current-source
    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 \
      git -c credential.helper= fetch -q --no-tags --depth=1 \
      https://github.com/nakonechnc34-code/telegram-bot.git "$REV" 91bd5f0c21343215f4e3d12f1957531e08e708b0
    git checkout -q --detach "$REV"
    python3 -I deploy/current_sales_private/prepare_reader.py --materialize "$REV" "$VERIFIED_WHEEL" "$NEW_CTX"
    test "$(docker image inspect -f '{{.Id}}' python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d)" = sha256:179b34bd0da8f57b02f2efb4ae3025b2c47cd232ee12c143be868bfdc6335666
    DOCKER_BUILDKIT=0 docker build --pull=false --network=none --platform=linux/amd64 -t "wokker-sales-private:$REV" "$NEW_CTX"

Retain exact local image config ID and external
approval of the deployment. The minimal reader image contains only the
two pinned calculation files, reader/contract and exact wheel, no
portal/source/provider code. Before starting inspect the candidate
container's actual image ID, network=none, readonly root, exact mounts,
cgroup limits, UID, no published ports, no secrets/production env. Only
after independently qualified new projection volume/peer ACL and
separate verified IPC volume (owner 10002 group11002 mode2750):

    docker create --name "$NEW_READER" --pull never --network none --read-only \
      --cap-drop ALL --security-opt no-new-privileges:true --user 10002:11002 \
      --cpus 1 --memory 512m --memory-swap 512m --pids-limit 64 --ulimit core=0:0 \
      --log-driver none --mount "type=volume,src=$QUALIFIED_PG_SOCKET,dst=/run/postgresql,readonly" \
      --mount "type=volume,src=$PRIVATE_IPC,dst=/reader" \
      --mount "type=bind,src=$READER_BINDING,dst=/bindings/reader.json,readonly" \
      --mount "type=bind,src=$SOURCE_RECEIPT,dst=/bindings/source.json,readonly" \
      --mount "type=bind,src=$IPC_KEY,dst=/keys/ipc,readonly" \
      "$VERIFIED_READER_IMAGE_ID" --armed-read-only /bindings/reader.json "$READER_BINDING_SHA"

Capture returned container ID privately. `docker start "$NEW_READER"`
only after external inspection. No --restart auto or public port. The
existing independently qualified portal gateway mounts only the same
IPC volume read-only, own portal binding/authority receipt and the IPC key read-only:
call `route.mount(app, load_portal(private_path, approved_sha))` after
native central session registration, before app.freeze/start. This is
a real registration hook, NOT a new auth runtime. The current #998
native actual authority/ACL/first-login contract remains external HOLD;
do not mount in the public app or independently mint sessions here.

Accept after current native mobile login, exact scoped POST, both date
values equal the independently approved real qualified source; no extra
provider permit count, closed/office/foreign/forged denied, no separate
module login, expiry/role/logout including completed IPC denied, no
unsupported routes. Stop only this reader → 503 while central session
and portal/kernel/PG IDs and starts remain unchanged. Start same exact
reader → recovery if same valid binding, no data change. A stale snapshot
is explicitly stale, never live; no source fallback. Rollback stop only
the recorded exact reader container and unmount/disable this route;
preserve data, central sessions and other containers. Retain prior exact
reader image/config ID for separately approved rollback; no prune, no
automatic retry, no grant reset. If SIGKILL leaves a socket, HOLD until
owner verifies only recorded reader is stopped and cleans the exact
known socket; never delete a different active socket.

CI synthetic exercise reuses exact #982 publisher with a separately
constructed synthetic receipt (no source call), binary profile #1002,
actual PG17.12 peer role, distinct minimal reader process, native
central TLS Unix HTTP and one registered route. Synthetic scopes/owner
only; no actual authority/source proof, live publisher, VPS or production.
