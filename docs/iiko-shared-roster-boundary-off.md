# Shared admission: actual asynchronous roster boundary (OFF)

Stacked after #822. Exact existing roster transport entry is
`utils/iiko_roster_pilot.py:_json_post`, imported directly into
`utils/iiko_roster_network.py`. Both pilot and network calls use only
`/api/v2/access_token` and `/api/employees/v1/attendance/list`.
The actual entry points retain existing scope parsing, auth, pagination,
TLS/redirect/body limits, 429 feedback and unavailable-not-empty behaviour.
Foreground, historical refresh and warm/cache-miss network routes reach this
same transport through read_network_attendance; no route or scheduler changes.
No arbitrary provider URL, auth path or new network operation.

Absent/0 WOKKER_IIKO_SHARED_ADMISSION_ENABLED means exact legacy call with
no added checks, waits or broker import. When enabled the roster lane uses
existing WOKKER_IIKO_ROSTER_ATTENDANCE_APP_ID/CLIENT_SECRET/API_KEY,
not fabricated Sales values. The HMAC must match the one owner-provisioned
account grant; distinct credentials are not assumed to be the same account.
A matching token can be used only after guarded auth, under the same
credential scope and revision. Existing roster cache may reuse a still
bound token; on registry expiry it refreshes on its existing permitted read.
No separate background token loop.

DB claims/finishes run in worker threads, never block the async loop.
One bounded pre-claim pacing wait (max 3 s, up to 7 attempts) only when
the prior method/account cooldown is short and no permit was issued.
This also fixes guarded sync sequential auth/read for short configured limits.
Busy, held uncertain/long cooldown, malformed scope, DB exception and
any provider result are not retried. Cancellation during claim may leave
a committed lease (no HTTP starts); cancellation during provider invocation
marks unknown via a fenced completion and leaves the account held. No
release merely on expiration. Concurrent sync/async reads share one
account row and lease. The attendance lane uses same account and auth bucket,
with an attendance-specific method bucket.

This is still OFF: actual account/key ownership equality or separately
verified same-account mapping (not implemented for distinct credentials),
provider method limits, full shared consumers, real TLS, runtime SQL
privileges/backup, real throughput and controlled worker quiescence are
unverified. Actual stop-list transport, external vendor/delivery consumers
sharing a key and any separate direct provider probes remain unadopted.
If proven different accounts, use separately approved per-account provisioning
rather than inventing equality; this one-account grant deliberately blocks.
No production DB/schema/flag/live iiko/Telegram/webhook changes.

Tests use existing mocked aiohttp sessions through both actual pilot and
network entry points and actual sync Sales iiko_request, with restricted
role PostgreSQL on disposable CI. Sequential auth/read pacing, scope mismatch,
cross-lane single lease and cancellation HOLD. Actual provider behaviour and
real operating cadence are not demonstrated.
