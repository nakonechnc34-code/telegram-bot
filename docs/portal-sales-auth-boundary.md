# Portal browser auth bridge — synthetic design, not an installed service

Stacked on the independently green, still OFF/unreleased #890 reader so the
fixture reuses the actual common directory projection and strict dedicated
read-only TLS role. Only tests/docs/workflow added in this draft; neither
runtime routing nor production behavior is changed. Main is not a merge
target for this stacked proof until its dependency is explicitly reviewed.

The existing portal cookie is domain-separated and only accepted for exact
wokkeruser.ru; POST requires exact Origin and same-origin fetch metadata.
routes.portal_session.get_portal_session_user calls the current
_sync_get_session_user: an atomic UPDATE web_sessions.last_used_at WHERE
token matches and last_used_at within TTL, then fresh _sync_get_user and
staff-only/fired check. This session touch is a legitimate existing write.
Do not transform it into SELECT, bypass it, use a stale role cache, grant a
read-only Sales process blanket UPDATE or accept client asserted identity.
Keep centralized touch/issuance/logout/revocation in core. A separately
reviewed exact session-touch function with its own narrow role is another
option, but not necessary for this design.

## Proposed private flow

Public reverse proxy routes exact POST /api/sales/restaurants portal-cookie
context to Core (same URL; ordinary Bearer lane separately). Core calls
actual primary_enabled, exact X-Wokker-Portal=sales, existing session user,
ordinary standards specialist exclusion and sales_allowed. Reject client
internal assertion headers or mixed Bearer. Core parses exact directory
request and computes authorized list via existing _sales_restaurant_scope
with the same legacy territory semantics; NOT the network-wide mobile
portal_read mode. Core sends only the bounded list, subject ID, role scope,
SHA256 of raw body, exact method/path, reader challenge nonce/epoch, issued
and expires (5 seconds). Ed25519 signature from Core private key; reader
has public only. No cookie, session DB key, raw bearer, full user row,
password hash or confidential provider credential crosses this boundary.

Reader accepts exact path with a valid signature only, independently checks
canonical payload, body digest, method/path, role/subject shape, bounded
unique scope, TTL, own process epoch and fresh one-use challenge. Consume
challenge atomically before read; wrong body/method/path or invalid signature
cannot consume valid challenge. New reader epoch invalidates outstanding
assertions after restart, unlike a bare in-memory replay cache. Do not retry
on uncertainty, don't cache assertions; next public request reauthenticates
and touches the session in Core. A request already admitted immediately
before logout has the same in-flight semantics as today's route; next
request must fail. A stronger cross-process revocation fence through reader
execution would need explicit further design, not promised here.

Production needs a private root-controlled Unix socket with peer identity,
or mTLS, isolated signing key service account, public key pin/rotation,
separate local permissions, no externally routed challenge/read listener,
bounded network and concurrency, no assertion logging; Core is a shared
auth dependency. Test loopback HTTP is not production transport security.
Test-generated key material exists only in disposable processes. Signer
private only Core, verifier public only reader; test harness generates and
uses synthetic key to challenge negative protocol paths. No production key,
database, provider send, user data or network destination. Auth remains at
Core, so updating reader does not reload entire site.

## Sales route inventory at main 8eb8241f

The following is a routing classification, not a blanket authorization claim.
POST does not mean write and GET does not prove a side-effect-free route.
Each extraction requires audited scope, dependencies, exact ACL, input/body
action, session semantics, CI and a separate controlled deployment.

| Boundary | Exact routes/actions (/api/sales prefix unless stated) |
|---|---|
| Core identity | POST login/logout (issued/revoked Sales session), me (identity/config projection). Keep with auth initially. |
| First local read lane | POST restaurants (directory and optional history/aggregate). #890 Bearer-only; this fixture portal cookie. |
| Candidate local analytics reads | POST hourly-comparison, hourly-average, restaurant-turnover, order-type-report, dashboard, products, records, rating, export (XLSX CPU/memory), GET template. Verify individual queries, all-history/historical closed scope and identity masking, mobile dashboard options. |
| Mixed action settings, do not split by path | GET/PUT settings/rating-goals; GET settings/rating-products/catalogue; GET/PUT settings/rating-products/{category}; GET/POST settings/telegram-schedule; GET/PUT settings/daily-report; GET/POST manual-turnover; POST order-type-settings; POST plans (get/save/preview_month/save_month). Method/action aware and worker/permission review; write route stays Core while migrating. |
| Protected local diagnostics | POST iiko/configured-restaurants, GET iiko/pause-status, POST iiko/snapshot-diagnostic. Superadmin settings scope, no provider call in snapshot diagnostic; never ordinary analytics route. |
| Provider/worker control | POST iiko/check, transport-check, saved-olap, catalogue-check, product-preview, rating-cash-check, source-preview, preview; GET/POST iiko/checks-history (POST start/stop job, GET state); POST iiko/emergency-sync (preview/apply). Even read-looking provider calls consume shared admission and owner scopes; separate iiko worker and durable ledger first. |
| Delivery side effects | POST settings/telegram-demo may send a preview; separate explicit destinations/receipt claim; never automatic reader. |
| Retired file APIs | POST upload, imports/delete are retired handlers in current registration; never map to old underlying mutation functions and never restore them by accident. |
| Portal/mobile distinct read APIs | GET /api/portal/sales/restaurants; POST /api/portal/sales/home-preview and /api/portal/sales/{overview,plans,rating}; GET /api/sales/android-mobile/restaurants; POST /api/sales/android-mobile/{overview,plans,rating}. Distinct cookie or Android auth, mobile network visibility, standards-specialist policy, separate tests before extraction. |
| Static page/assets | /portal-pilot/sales, /sales/mobile and exact mobile assets, /sales/workspace and module launcher, legacy /sales. Core auth and versioned static assets; no cookie/session weakening. |

Workers: app.main unconditionally starts Sales Telegram schedule, Control
schedule/cleanup and email. Optional iiko Sales import/rating, Telegram reminders,
Vendor/Yandex workers; check-history job and other startup/shutdown contexts.
Each job has a single owner and scoped credentials; retain shared iiko admission,
durable claims and positive receipts. Do not duplicate generic app.main as
service boxes, and never run two writable restored databases/senders.

Order after shared auth + exact route: qualify standalone Vendor (#845) and
Sales read (directory then local analytics in small batches); separate Sales
settings writes and iiko job ownership; Control reads/photo/PDF, followed by
its writes/schedule/email with guest identity rules and shared files; Табель/
Расписание read lanes then payroll approval/attendance/push ownership. Public
same origin and central auth stay; independently pinned image and startup
migration operator per host; deploy only changed service, compatibility
matrix and rollback without replay. Real deployment requires separate review.
