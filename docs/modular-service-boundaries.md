# Independent service deployment on the single paid VPS — phased HOLD

No runtime feature is enabled by this test. No production config, migration,
server, database, image publication or routing is touched. Existing monolith
is unchanged. Use one HTTPS reverse proxy and one private PostgreSQL17; do not
publish DB port 5432, duplicate the live DB or start two sender copies.

## Boundaries and order

| Service | Boundary | Qualification before switching |
|---|---|---|
| Core | Portal, login/logout/password/session revocation, admin and common APIs/static shell | Remains the default upstream. Keep shared exact session issuance/revocation, CSRF/same-origin, login rate limits, secure cookie flags, MIME/CSP. |
| Vendor/reviews worker | Existing independent python -m scripts.vendor_worker mode from #845 | Actual role/ACL/RLS, v1 control row and owner epoch, session advisory lock and exact receipt fencing; stop old inline owner before changing mode. Health and last receipt, no uncertain retry. |
| Sales | Begin with exact route/method and Bearer-only read operation. Later network-wide/territory filters, imports, plans, iiko and Sales Telegram job independently | Verify shared role, session/permission, cookie Origin, historical scope, closed/office rules, file writes, API shape, static asset compatibility; no changes to route semantics. |
| Control | Mobile and desktop scope, photos/receipt cleanup, PDF, email, scheduled checks | Keep shared attachment access and upload atomicity; explicit owner of schedule/email/cleanup. Guest identity server-side permissions and private cache isolation. |
| Табель/Расписание | Separate bounded read/write lane and attendance/schedule jobs | Authoritative payroll locking/approval, employee role/territory, schedule publication, iiko admission, push receipt and single worker ownership. |
| Bot / messages | Separate durable jobs only after exact sender claim fencing | Bot/reviews/ratings/notifications must not share unguarded sender or global startup. Distinct scopes and credential stores. |

Do not start a copy of app.py for each box. Today app.main() unconditionally
creates Control schedule/receipt cleanup, Control email, Sales Telegram schedule,
then optional Vendor receiver/intake, Yandex review/rating, iiko import/rating,
reminder workers; aiohttp startup also has notification, employee-auth and
one-shot provisioning contexts. Mount only explicitly audited route handlers
and startup contexts in each extracted service. Static resources and module
HTML currently share root paths and asset caches; use same-origin versioned
assets, exact proxy route/method allowlist, no broad /api/sales prefix split
until all actions are audited. POST is used even for read, and a single POST
can contain both read and write action. Never route solely by URL prefix
without reviewing mixed actions. Keep secret guest, employee, territorial and
separate Sales auth boundaries; a sales bearer is not a portal/admin token.

Single approved operator performs backward-compatible schema migrations once
outside all app startup, version pin per service. Use additive expand/contract
with compatibility matrix; destructive or incompatible migration requires all
dependent services quiescent and its own maintenance window. Same DB receipts
and claims are authoritative. Reverse proxy retains public URL, secure cookie
path, trusted forwarded headers and upload limits. No internal service public
listener. Independent per-service image digests from hosted CI with exact
approved provenance (#887 rehearsal), restart only changed box, preflight/smoke,
atomic upstream swap only for proven read-only services. Keep last verified
image/digest and bounded rollback; don't replay jobs, and don't roll back schema
or writes blindly. Old Amvera remains live until a separate migration approval.

## Capacity

4 vCPU / 8 GB / 80 GB is plausible for modular *lean* processes, not five full
monolith copies. Initial planning only: PG 1.5–2 GiB, core 1.5–2 GiB, Sales
0.5 GiB, Vendor/bot worker 0.5 GiB, later Control and Табель each 0.5 GiB, edge
~128 MiB. Keep ~2 GiB headroom for OS, cache, WAL, imports/PDF jobs. Allocate CPU
shares/limits totaling no more than 4 vCPU, avoid parallel heavy builds/imports,
bound each worker concurrency. Current general pools max 20 sync + 10 async per
process, so cloning them into each box would overcommit DB; explicit smaller
per-lane pool limits and total live connection/wait/load tests are release
gates, not implemented here. Keep 20% disk reserve plus backup/restore temporary
space and complete /data inventory. Same server fee, no extra hosting product;
actual p95/p99 latency, IOPS, peak memory, full concurrent resources and
availability of required egress on this VPS remain unproven.

## Narrow synthetic milestone

Actual existing POST /api/sales/restaurants handler (auth decorator and scope
unchanged) is mounted in a separate test-only aiohttp process without importing
app.py, migrations or any worker/cleanup context. Real disposable PG17 contains
synthetic users, session and restaurant generated by actual app migrations and
core HTTP login/write. Independent restricted read-only role receives only
the fixture ACL required by the handler. Its current legacy SELECT u.* does
read broad user row fields; this is **not** a production least-privilege
authorization interface or grants manifest. A real deploy needs a reviewed
projection/session-validation boundary, custom TLS per role, explicit pool
limits and schema compatibility. The test only qualifies Bearer access; portal
cookie authentication writes session touch state, so the new test lane denies
cookie and X-Wokker-Portal entirely rather than weakening exact Origin checks
or adding write rights. All portal requests must stay with core meanwhile. The
test rejects wrong Origin if supplied and excludes mutations/other paths. It
proves shared revocation, exact response equivalence, separate Sales process
stop/start while original core HTTP and admin session remain available. No
notification send or provider worker is started; core is registered app
lifecycle only, **not** app.main worker topology. The test is not a deployed
proxy, actual mobile/portal/restaurant-specific access matrix, complete Sales
split, or zero-downtime production/runbook proof.

All changes are proof/documentation only. Keep current routing and processes
unchanged. A safe implementation proposal can follow only after exact CI
and separate owner review of scope and live provisioning.
