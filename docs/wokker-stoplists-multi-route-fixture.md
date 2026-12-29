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

## Bounded coordinator rehearsal

`utils.stoplists_cycle_fixture.poll_once` connects one durable poll claim to
one synthetic batch read, an independent exact verifier and atomic multi-route
publication. No default provider or verifier is wired. The existing fixture
flags and disposable concrete store still gate the whole cycle. Each published
snapshot must be observed within its claimed poll interval, and publication
checks the exact unexpired durable token in the same transaction. Source
failure, no trusted freshness proofs, expired token or cancellation cannot
start an immediate reread, overwrite last-good, or reserve Telegram alerts.
The standalone fixture publication API is retained for existing synthetic
rehearsals; the coordinator always supplies a claim. No Telegram dispatcher,
app startup, real source or production adapter is added.

Official iiko documents: [stop-list reading](https://api.iiko.help/docs/en/guides/stop-lists/)
explains the item-added timestamp and explicit empty group; [diagnostics](https://api.iiko.help/docs/en/concepts/cloud-api-diagnostics/)
explains that `isAlive` proves a front check-in, not fresh stop-list contents.
[Webhooks](https://api.iiko.help/docs/guides/webhooks/) describe StopListUpdate as
an invalidation signal only; a single URL per organization must not be changed.
None establishes an authoritative live snapshot age bound. Current
[authorization guidance](https://api.iiko.help/docs/concepts/authorization/)
describes v2 appId/clientSecret/apiKey; the dedicated v1 preflight is not a
universal credential requirement. Key-specific shared limits, owner-authorized
credentials, identity map, verifier and independent production ACL/store all
still require qualification. No credentials or real provider calls were made.
