# Staff News FCM distributed admission (OFF)

Historical stage evidence. For the combined stack's current scope and remaining activation prerequisites, see [Staff Schedule FCM distributed admission](wokker-provider-schedule-gate-review.md).

Stacked on #835 7c2171d0. **Only one real sender** is wired: existing unified
staff News FCM. No other provider, no real calls, production flags/DB or release.
Absent/empty/0 `WOKKER_PROVIDER_NEWS_GATE` leaves existing path unchanged.
Mode 1 requires existing staff audience, local staff drain ON and two explicit
UUIDs `WOKKER_PROVIDER_NEWS_SCOPE` / `WOKKER_PROVIDER_NEWS_GENERATION`. Invalid
or missing config blocks admission and readiness. These are reviewed scope/
generation identities, not credentials. Gate failures mark local uncertainty.

On the existing restricted News pool, one transaction reserves a unique
opaque permit and runs the existing android_news claim; no provider call
before commit. In the no-row case the exact permit is terminal inside the
same transaction without I/O. On provider result, existing finish_news and
permit finish commit together; terminal requires exact accepted/rejected
state. Unknown or mismatch remains unknown, cancellation/commit loss leaves
active, no replay or automatic reopening/expiry. No raw recipient or provider
token lives in the permit table. Both local drain and durable claim guard
remain in force, not replaced by a process-local lock.

[Review role/ACL SQL](sql/wokker-provider-quiescence-news-review.sql) is
separate from startup. Requires verified operator, explicit migration
approval and first [review primitive](sql/wokker-provider-quiescence-review.sql).
Distinct NOLOGIN, nonprivileged definer, FORCE RLS, explicit minimal table
privileges only in review schema, two SECURITY DEFINER wrappers with fixed
search_path; NEWS login grants only those wrappers. Runtime checks exact
catalog identity, role attributes, wrapper ownership, RLS/ACL and no direct
table or generic function access before every reservation. SQL binds the only
reviewed generation/scope via a singleton operator-managed row and pins lane
FCM. No binding/secret or production grants installed. Never mutate the
binding while an earlier generation may have active or unknown permits.
Never derive quiescence from a new empty review schema: prove actual old
image stopped, existing durable claims reconciled, provider completion and
scope before first initialization. Then separately review any generation
transition and operator policies; no automatic reopen function.

Local: 14/14 fake worker/lifecycle tests, including actual News transaction
ordering (accepted, uncertain, no-row). Fresh disposable real PG16 direct
restricted NEWS login passed exact catalog check, reserve/drain/unknown and
permission denial for direct tables and generic reserve; stopped afterward.
Restored PG fixture additionally sends actual staff News claim via an
independent restricted-role old process, then new process denied after drain;
fake late accept remains unknown, existing durable claim pause/expiry
unchanged. This is not a full live dual-image deployment; fixture SET ROLE is
not production identity evidence. SQL uses existing CI roles only, no real
delivery. Remaining: other staff FCM schedule, iOS, SMTP and all other workers
must be wired and prove shared scope/claim compatibility; platform grace,
provider remote completion, backup/restore and real role/ACL/owner checks
still required. Do not activate #774 or zeroDowntime from this PR.
