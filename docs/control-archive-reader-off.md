# Control archive private list reader — OFF, original WOKKER site only

One narrow list endpoint only. Public WOKKER portal route remains the existing
POST /api/control/checks/archive/list. Core calls the existing control_user
and mobile bound_user (cookie + context nonce, exact Host/Origin/mobile,
session touch/revocation, executor_kind) and archive.policy first. Only the
already-bound mobile portal context can delegate. Legacy Bearer/guest paths
stay with existing Core for compatibility; no authorization to expose a
standalone public login or new public module URL. All employees use the
original WOKKER HTTPS portal; retire legacy direct logins only after a separate
compatible migration and explicit approval. The reader has **no TCP listener**,
login, cookie, session DB key, user record, author information, photo/PDF
read/write, email, notifications, worker, app.py import or startup migrations.

The new flags WOKKER_CONTROL_ARCHIVE_CORE_ENABLED and
WOKKER_CONTROL_ARCHIVE_READER_ENABLED default absent/0. Neither is set by
release. Core flag OFF preserves the exact old code path; malformed or
unavailable selected reader returns 503, not silently fallback. Core still
serves everything else including detail/download, original guest identity
policy (HR/project/superadmin only), full execution/evidence and legacy paths.
TU network archive list scope unchanged, ordinary own admin filters unchanged.
Reader list never discloses an author, even privileged users.

## Internal transport and independent update

Require Linux distinct non-root Core/reader UID, shared socket GID,
root-controlled configuration. Set WOKKER_CONTROL_ARCHIVE_CORE_UID,
READER_UID, SOCKET_GID, SOCKET (exact absolute path ending
control-archive.sock; parent must be owned by reader, group socket GID,
mode 2750, no symlink). Socket mode 0660; Core checks actual socket owner,
group, mode; reader checks Unix SO_PEERCRED exact UID on every request.
No service public host port. Private shared directory mount for two
independently versioned services, no arbitrary route proxy or public
challenge. Core key file raw Ed25519 32 bytes owner Core mode 0600,
WOKKER_CONTROL_ARCHIVE_PRIVATE_KEY_FILE, public key SHA256 independently
pinned as WOKKER_CONTROL_ARCHIVE_PUBLIC_KEY_SHA256. Reader receives only
raw public file (PUBLIC_KEY_FILE, owner root/Core, no group/world write),
never private key. Use separate secret volume and explicitly approved key
provisioning/rotation. No raw bearer, cookie, user identity or person IDs
forwarded: signed short-lived ticket contains only scope (network/own
restaurant key), exact method/path/raw body SHA256, issue/expiry (5s) and
reader-specific fresh nonce/epoch. Replay, wrong path/body/signature, old
epoch and wrong peer fail. Core rejects internal assertion supplied by
browser. Response exact list schema/no author and scoped restaurant match
validated again. No retry or use of stale tickets; fresh public request
reauthenticates at Core, including logout/firing/permission changes.
In-flight already-authorized reads retain old semantics.

Reader pool async 1–2 and two concurrent reads; explicit DB/network/HTTP
timeouts. Graceful SIGTERM bounded drain and only its exact created socket
unlinked after cleanup. Stale socket after crash requires operator proof
that no reader owns it; never blindly unlink. Update reader independently
while Core remains running; expect selected list 503 during downtime if
not staged behind a reviewed separate socket/atomic Core switch. Other
Control routes and portal continue. No transparent service fallback or
auto route change. Keep last verified image, exact approved commit/digest,
backward-compatible view contract and separate migration operator. Route
all public requests to original Core; no proxy rewrite beyond that.

## Mandatory independent DB qualification

Review-only SQL in docs/sql/control-archive-projection-review-only.sql is
not an application migration. It creates a NOLOGIN view owner with only
specific base column access, two security-barrier projection views,
and separate initially NOLOGIN reader role. Actual LOGIN credential,
PG role/default ACL inventory, RLS policy review, owner grant and restore
are separate explicitly approved operator tasks. Never grant broad underlying
table SELECT or change PUBLIC/TEMP/EXECUTE/RLS to force a check green. Native
DB private hostname and CA pin, no DB host port, no existing DATABASE_URL or
ADMIN_PASSWORD, RUN_MIGRATIONS=false.

Reader settings WOKKER_CONTROL_ARCHIVE_DB_URL/HOST/NAME/MAJOR (16 or 17),
CA_FILE/CA_SHA256, VISIBLE_CHECKS_SHA256 and VISIBLE_RESTAURANTS_SHA256 from
the independently reviewed canonical pg_get_viewdef (search_path=pg_catalog);
actual endpoint and database identity must match verified Core DB. Exact
DNS, port5432, verify-full TLS1.2+, backend pg_stat_ssl, server major, primary,
current/session role, no elevated attrs/membership/DB CREATE/TEMP, role
owner, view shape/columns/security barrier/view definition hashes, base-column
owner rights only, no reader base privileges/user functions/sequence writes.
Reattest on each read and physical pool connection. Views expose only completed
check id, restaurant key, time, score, boolean guest, public restaurant
labels, opaque grouping rank; raw guest/completed_by IDs, user names,
password hashes, template definitions, answers, photos and sessions absent.
Projection owner NOLOGIN has no user/session/photo privilege or role members.
Read-only transaction for all reader operations. Any discrepancy HOLD.
Do not expose reader credentials to Core, or operator credentials to reader.

## Scope of verification

Actual PG16/17 disposable TLS, two separate Linux UIDs and same-origin actual
WOKKER mobile login/module launch/genuine context grant; exact manual SQL
applied **only** to fixture. Original and delegated list responses, TU network
and ordinary own scope, hidden closed/office/pending/trash/unknown and author
detail policy, wrong origin/internal header/nonce, ACL drift, wrong CA/hostname,
restart while original Core endpoint and detail remain accessible, logout.
Synthetic protocol replay/expiry/epoch and response projection tests.
No real VPS, production data/roles/default ACL, current public proxy routes,
signing keys, source permissions or provider side effects tested. Measure
actual schema permission attestation p95/CPU, pool bounds, request load,
storage, private socket provisioning and process supervision before enable.
This is one internal read-only service, not an entire Control split.
