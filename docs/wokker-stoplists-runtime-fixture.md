# Stop-list runtime integration fixture (OFF)

Separate stacked draft: no app.py registration, production DSN, network client,
scheduler startup, migration, webhook or real sending. `FixtureScheduler.begin/tick`
connects the four-step bounded adapter to the explicit local test workflow.
`publish` joins reconciliation, persistence and existing durable outbox reservations
in one disposable PostgreSQL transaction (including first silent baseline).
One fixture route with immutable approved scope and revision; scope or config
changes stop instead of resetting generation. Separate flags
`WOKKER_STOPLIST_RUNTIME_FIXTURE_READ` and `WOKKER_STOPLIST_RUNTIME_FIXTURE_DISPATCH`
default OFF; both also require the existing fixture flag and concrete local store.
Dispatch accepts only ScriptedMockSender and quarantines expired claims.
Report generation combines exact confirmed groups, preserves unknown/stale as
unknown, and reserves one daily route slot. Oversize/conflict/commit error
rolls back publication atomically rather than losing event evidence.

Production blockers stay explicit: real shared normal admission across all
Sales consumers; verified credential owner and stop-list permissions; exact
freshness semantics; complete group mapping; multi-route durable state and
authoritative revocation, actual SQL ACL/RLS and recipient proof; provider
receipts and unknown delivery recovery; actual worker startup/shutdown. No
production migration or automatic activation is proposed by this draft.
