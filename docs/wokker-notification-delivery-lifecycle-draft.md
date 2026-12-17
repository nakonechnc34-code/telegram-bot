# Durable work notification delivery (draft, no runner)

The isolated SQL and transaction helpers model delivery entitlement after the
existing notification recipient claim. Not wired to producers, Firebase, startup,
cron or application configuration. Tests only use disposable PostgreSQL.

1. In the short transaction where role, source and initial consent are checked,
   insert the event/account claim and stage exactly one delivery for it. If the
   transaction rolls back, claim and delivery must both roll back. Never log the
   recipient, session, token, opaque references or provider response.
2. Recover an expired bounded page, then acquire at most 20 ready rows using
   PostgreSQL row locking. Commit. The generation fences a worker with an expired
   lease. Restart before the send decision may safely reclaim the row without
   counting an attempt.
3. In a separate short transaction recheck the same event, current role/audience
   and exact still opted-in registration. Record the decision via
   `authorize_send`, commit, and close the transaction. Only for a successfully
   committed true result may the caller immediately send one generic data hint
   to that exact registration. If commit status is unknown, do not send. Never
   hold a database lock through provider I/O.
4. In a new short transaction finish from a strictly validated reply. Only a
   definitive FCM structured `429 RESOURCE_EXHAUSTED` is retryable in this draft.
   Honor a validated Retry-After (minimum 60 seconds). If absent use a bounded
   exponential floor of 60 seconds, then 120 seconds; an unrepresentable delay is not grounds to
   retry earlier. Maximum three network attempts, and only before the original
   event deadline. Generic HTTP errors, 5xx, socket errors or a malformed
   provider reply are ambiguous, not retry candidates.
5. Process restart, lost lease or lost acknowledgement after committing the
   network decision becomes terminal `uncertain`. It must not be retried:
   Firebase may already have accepted the send. Bookkeeping can show accepted
   by the provider but cannot claim arrival on the phone.
6. Reap leases periodically when a runner is separately reviewed. With a
   cursor-based selector, release database cursors before awaiting network,
   protect worker controls and rollout flags separately, and test expired
   runtime consent/role changes and event replay. This state machine keeps
   one row per account/event and stores no device token or payload. Late revoked
   users cannot use the hint to open content because the native endpoint must
   still check current access.

Migration/restore plan and actual execution are separate work: the SQL refers
to the existing recipient-claim primary key and must not run automatically.
Keep the existing draft flags, dispatchers, Wokker OTP/OTA and installed APK
untouched until explicit production review and approval.
