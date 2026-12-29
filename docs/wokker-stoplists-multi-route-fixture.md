# Multi-route stop-list publisher (OFF)

Stacked on #828: one admitted, bounded stop-list source batch feeds every
registered destination. No per-restaurant provider query. The batch is not
itself proof of freshness. The existing independent exact FreshnessProof
contract is required; incomplete/missing/unknown source data never becomes
an empty list or a removal. First complete baseline is silent. Immediate
notifications and one scheduled Moscow-day summary remain independent.

Disposable PostgreSQL owner provisions one exact source authority and immutable
route grants, with revision, pinned recipient, expiry, full restaurant scope
and names. A route may cover a distinct or overlapping subset of the source;
the union must match all configured groups, and each chat/topic must be unique.
A durable, shared five-minute polling slot permits a single source cycle across
all routes and processes. A committed lease prevents competing polls; lost or
expired claims wait a full further interval, not an immediate retry. No provider
loop is registered. The single global writer locks state and grants, reserves every active route's
events and daily slots in the existing outbox, then updates group generations
in the same transaction. Any route failure rolls back the entire publication.
Revoked routes are ignored while other destinations remain active, cannot be
silently reactivated, and their queued rows remain retained but undeliverable.
Every outbox row is bound to the exact route; unbound or singleton rows fail
closed. No silent grant creation, rewriting or rebaseline. Expiry is fixed.

`WOKKER_STOPLIST_MULTI_ROUTE_FIXTURE=1` is separate from the existing fixture,
read and dispatch flags (all default OFF). Only the concrete local FixtureStore
and ScriptedMockSender are accepted. Mock claim is committed before the
scripted sender, checked against current grant again, CAS completed by exact
token; expired/unknown delivery stays quarantined. No actual provider call,
Telegram, production route, DB role, DDL, startup or scheduling is added.

Remaining live blockers: actual owner-approved iikoCloud access and shared
quota equality (Sales, roster and any other consumers); exact source freshness
verifier and dictionary/name/group mapping; production DB role, forced RLS/ACL
and reviewed migration; owner-authorized live route activation, safe stale
outbox and revocation policy, actual Telegram group/topic membership, receipt
and no-replay behavior, controlled pilot and startup/shutdown orchestration.
The operator should ultimately enter a single Telegram group/topic for each
desired route; no 18 point-by-point manual qualification. This fixture does
not prove production readiness.
