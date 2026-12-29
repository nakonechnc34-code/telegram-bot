# Standalone Sales directory reader — OFF, explicit operator qualification required

One exact route, POST /api/sales/restaurants with a legacy Sales Bearer. The
existing monolith remains the normal entry and serves all other traffic.
The standalone service is not the full Sales module. Do not send portal-cookie
or X-Wokker-Portal clients to it; portal authentication touches last_used_at and
must preserve its existing exact Origin/CSRF/revocation semantics. No refresh,
login, password, logout, admin, upload, download, write, provider, static,
notification or worker endpoint is mounted. A single shared directory query and
pure existing role predicates avoid policy drift from the existing route.
The separate Bearer check reads only user_id, position, admin/superadmin/fired,
permissions, session hash, expiry (and permitted directory projection), never
password_hash, medbook, phone or raw bearer storage. No fallback or other pool.

## Manual runtime contract (not a provisioning command)

- WOKKER_SALES_READ_SERVICE_ENABLED=1 and RUN_MIGRATIONS=false are required.
  Unset or 0 exits without opening database/HTTP; malformed modes fail closed.
- Independent WOKKER_SALES_READ_SERVICE_DATABASE_URL, HOST, DB, MAJOR (16 or 17),
  CA_FILE (absolute normal path, regular, non-group/world-writable), CA_SHA256.
  Require exact DNS hostname, port5432, database, role wokker_sales_read_runtime
  and sslmode=verify-full; pinned CA bytes, TLS1.2+, backend pg_stat_ssl and
  PG server identity/major, primary server. No existing DATABASE_URL or legacy
  pool mode, no PostgreSQL environment overrides. Operator must keep dedicated
  secrets inaccessible to other service users, and same database as verified
  core; the lane cannot independently prove identity of a running core
  deployment, so compare exact core target and synthetic session revocation
  before routing. No actual provider credentials or .env file needed/passed.
- Exact column-only SELECT, see COLUMNS in utils/sales_read_service_db.py:
  users user_id,is_admin,is_super_admin,is_fired,position,permissions,full_name;
  sales_sessions token_hash,user_id,expires_at;
  restaurants key,name,address,territory_manager_id,force_status,sort;
  sales_records restaurant_key,sale_date,total_amount. No broad table access,
  no ownership, sequence permissions, database CREATE/TEMP, role memberships,
  elevated role flags, user-schema CREATE, function EXECUTE or other column
  grants. If existing PUBLIC grants make this impossible, HOLD; do not strip
  live PUBLIC grants blindly. Both physical connection init and each request
  attest actual identity/ACL in explicitly read-only repeatable-read transaction.
- Async pool 1–3, concurrent request cap 3; no sync pool. Bounded DB timeouts,
  no retry after failure. The ACL scan per request is deliberate safety
  overhead; actual schema-sized p95/CPU and load budgets must be measured before
  activating. Never scale with broad pool defaults.
- Non-root, native loopback only 127.0.0.1:18098. Secret-bearing app environment
  root-controlled, no app.py startup, no migrations, no background loops or
  other provider credentials, no production logs of access tokens. Exact
  public Host wokkeruser.ru; Origin absent (legacy desktop/native) or exact
  same-origin only; no cookie, no portal header, no other method/path/query,
  16 KiB JSON. Responses no-store. Reverse proxy must retain existing rate
  limit/security headers and TLS, never make the listener public.
- SIGTERM/SIGINT drain bounded read-only HTTP and pool. No claim/sender exists.

## Staged routing and release

Do not install or activate this candidate from a test result alone. First
verify actual role/ACL/RLS and shared DB identity against approved inventory,
separate operator grant/role provisioning, private DB TLS, origin and trusted
reverse-proxy behavior. Use exact CI-approved image per service and owner
approval; keep monolith and existing URL unchanged while manually testing
private loopback. Compare exact protected read responses against core (no
external sends, no duplicate login or session copying), including TU scope,
closed/history/office, expired/fired/revoked. Do not automatically mirror
sensitive requests or write paths. Auth tokens never emitted to logs.

Only after approved tests, configure edge route for exact POST /api/sales/restaurants
with single Bearer and no cookie/portal/query, exact Host/Origin. Default
everything else to core including X-Wokker-Portal and cookie, do not switch
a whole prefix. Retain central rate/admission and secure proxy configuration.
During service update build/stage new approved image, health check privately,
atomically select exact upstream only after qualification, or return route to
core and restart only Sales reader. Do not transparently retry a failed request
or fail open on permission/DB errors. Core remains running; no database
migration in reader, no new sender, no schema rollback. Maintain independently
versioned images and backward compatibility. Actual proxy matching and
readiness transition, single-host resource margin, production p95, real
permissions, native/portal user experience, all other Sales routes and working
jobs remain unverified. Separate review for cookie session touch and any
additional read/write routes, and independent single-owner job extraction.
