# Sales current directory internal bridge — OFF, original WOKKER login only

Exactly one existing route selected only after the actual sales_required
central portal auth (same Origin/Host, cookie, session last_used_at touch,
fresh role/fired/permission, no new public login). POST /api/sales/restaurants
with exact parsed {"directory_only":true} and X-Wokker-Portal=sales.
Historical date filters, metric/default body, other actions, legacy native
Bearer and all separate mobile APIs remain on original Core unchanged;
not automatic fallback. If selected reader unavailable, return 503 only
for that selected read; next ordinary request reauthenticates. No direct
public route/challenge/read or bearer login at reader. Core is the only
public gateway. Retire legacy login compatibility only in a separate
approved migration. Central scope existing TU territorial rules, closed
and office exclusion, no expansion to mobile network-TU policy.

Both WOKKER_SALES_PORTAL_DIRECTORY_CORE_ENABLED and READER_ENABLED
default absent/0; mutually exclusive per process. No changes to env or
Amvera config. No app.py, migrations, other routes, provider or worker
in reader. Core signs only authorized exact restaurant key list, not
identity/bearer/cookie/session/user row; ticket binds path/method/raw body
SHA256, short 5s validity, one-use reader challenge and restart epoch,
Ed25519 signature. Distinct non-root Linux UID, dedicated private
sales-portal-directory.sock parent owned reader/GID mode2750, socket0660,
SO_PEERCRED exact Core UID. Core private key raw local owner0600, reader
public key only, configured SHA256 pin and no symlink; separate mounts/UIDs.
Reject client internal ticket/mixed bearer on selected route. Never retry
uncertain result or use assertion as a browser credential. Reader checks
scope, output exact field schema and exact set of restaurants; mismatch
HOLD (e.g. active point changed between central scope and reader read).

Manual review-only SQL (not a migration) creates separate NOLOGIN storage
view owner minimal columns restaurants + manager user_id/position/full_name,
and NOLOGIN runtime role with SELECT only one security-barrier projection.
No raw users, password, sales_sessions, real session/auth data, sales
records, photos, worker or provider access for runtime. View independently
filters active restaurants, office, masks existing secret-guest manager
identity exactly as old directory. Core still validates output scope.
Role LOGIN/secret and actual PUBLIC/default ACL/RLS inventory separately
approved, no broad grant or disabling RLS. Dedicated pinned private
PG16/17 TLS1.2+, exact host/DB/role/major/primary/backend pg_stat_ssl, CA
bytes pin, canonical reviewed view-definition SHA256; exact effective
owner/column/ACL/function/sequence privilege attestation each physical
connection and every read-only transaction. Pool1–2 and admission2.
No existing DATABASE_URL or legacy fallback, RUN_MIGRATIONS=false.

This is only the current directory projection, not full Sales metrics or
a complete module deployment. Actual same-origin browser, old endpoints,
owner/TU scope, secret-guest masking, permission/session revocation,
wrong origin/mixed bearer/client ticket, separate reader UID, exact PG16/17
TLS/ACL, restart resilience are targeted in disposable CI. Actual
production role/ACL/RLS/CA/DB identity and sockets, current device,
resource p95, private container deployment and release approval remain
unproven. See separate #900 test-only packaging and #892 prototype,
#890 existing legacy standalone lane remains OFF and never exposed.
