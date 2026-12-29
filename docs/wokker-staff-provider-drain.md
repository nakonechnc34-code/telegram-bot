# Staff provider drain evidence (OFF)

Historical stage evidence. For the combined stack's current scope and remaining activation prerequisites, see [Staff Schedule FCM distributed admission](wokker-provider-schedule-gate-review.md).

Separate candidate following #821 on main 7bc5067d. Does not enable overlap,
change database claims, roles, routes, recipients, provider settings, worker
schedules, retries or Amvera configuration. `WOKKER_STAFF_PROVIDER_DRAIN`
is absent/empty/0 by default; only the staff audience is affected by mode 1.
Invalid config denies staff claims and readiness. Legacy/pilot send timeouts
remain unchanged. Do not select mode 1 in production from this document.

- News and Schedule FCM and iOS staff senders use one process-local task
  ledger after their existing committed DB claims. An uncertain outcome,
  timeout, cancelled await or failed terminal DB write closes staff admission
  and readiness for this process. No new send when the gate closes, including
  a claim already obtained while another worker was in flight; this preserves
  the existing conservative uncertain claim. No automatic replay.
- Provider calls are shielded from caller cancellation while explicitly
  tracked. On shutdown admission stops before worker cleanup, then the
  outer cleanup context observes provider tasks for at most 12 seconds.
  It does not cancel a thread, release an unknown remote permit or mark the
  original DB claim accepted after a lost caller receipt. The aggregate
  completion/active/uncertain log does not include credentials or identifiers.
- Local task completion alone is not remote completion. Sticky uncertainty
  is process-local; a later return never clears it. Restart does not recover
  a lost receipt. The existing durable claim is still the authoritative
  no-replay fence. Distributed admission and provider recovery, verified
  runtime roles, backup/restore, deployed Amvera termination grace and actual
  old/new full app behavior remain prerequisites. In particular asyncio
  default executor teardown can outlast the 12-second observation bound.
  The candidate does not force-kill tasks or advertise bounded process exit.
- SMTP remains unchanged. FCM credential preparation (before a committed
  claim) and nonstaff push are outside this first implementation. No
  production test, real push, live DB access or provider call is authorized.

Offline unit tests exercise OFF compatibility, invalid mode, admission closing,
sticky timeout/unknown, cancellation while a blocking mock provider is still
active, and eventual local completion without erasing uncertainty. Existing
isolated PostgreSQL rehearsal adds a fake FCM and fake iOS operation using the
actual durable claims from its restored fixture. A second real DB connection
cannot claim the same event while the old await is cancelled, nor after the
fake late acceptance. Original expired claims become unknown through the
previously tested pause path. This is not a fully running dual-image Amvera
test; runtime role/function and source/recipient controls remain unchanged.
