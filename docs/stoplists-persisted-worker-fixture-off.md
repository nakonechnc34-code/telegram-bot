# Isolated stop-list scheduling contract (OFF)

Separate same-VPS future service, no app.py startup, no production DDL.
Extends #934 synthetic multi-route/outbox with independent session lock,
operator owner/epoch and bounded wall-clock live fence. Test plan copy has
same id/owner/revision/plan fields as main's draft admin; exact separate
route and source authority hashes, recipient confirmation and validity are
still required. The plan copy is not production admin access or by itself
permission. A changed plan/owner/epoch, missing control, stale source or
lost session stops processing. No input from untrusted process options.
One durable poll claim before reading one shared immutable snapshot; at
most once per 5-minute interval after completion, expired poll waits a fresh
full interval before any replacement. Publication requires exact live poll
token/time; state+event/summary+outbox atomic. Moscow daily route slot is
unique even after restart. Separate scope keys for terminal/group; do not
emit restaurant-level add/remove for a point with multiple independent
terminal groups until an aggregation policy is proven. Summaries require
fresh proof for every group or state unknown, not "without stops".
Exact accepted mock receipt retained; uncertain/expired attempt never
replayed. Revalidate plan and authority under share locks through scripted
mock dispatch. Other route remains independently scoped.

Production stop-list entrypoint stays OFF/HOLD (#934). Actual direct plan
store #893 only handles authenticated draft CRUD. Future production
requires reviewed dedicated consumer role, exact immutable grant and
mapping, authorized collector snapshot/freshness contract, durable
production outbox and independent recipient proof. The #914/#920 common
iiko kernel currently addresses Sales snapshots; this PR does not invent
a stop-list provider endpoint or claim actual upstream integration.
No real iiko or Telegram, credentials, provider I/O, actual admin DB reads,
production role/RLS or VPS deployment. Existing fixtures remain compatible
without new control. Only tests explicitly provision new fixture tables.
