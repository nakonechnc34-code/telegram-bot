# Provider local SMTP drain and distributed quiescence review

Historical stage evidence. For the combined stack's current scope and remaining activation prerequisites, see [Staff Schedule FCM distributed admission](wokker-provider-schedule-gate-review.md).

Stacked on #824 exact e5f7b6a. **Both runtime switches default OFF, and the
distributed primitive is review-only and unwired.** No production DB calls,
schema install, permissions, providers, recipient changes or deployment.

- Separate `WOKKER_CONTROL_SMTP_DRAIN` OFF switch adds CONTROL email's actual
  process_one send_mail blocking thread to the same process-local provider
  ledger as staff FCM/iOS. Preserves prior explicit SMTP rejection retry
  policy, no new overall timeout, no new retry on ambiguous acceptance.
  If opt-in and cancelled/unknown/failed finalization, new SMTP claims and
  readiness are blocked. Existing durable sending -> unknown TTL is preserved.
  If flags OFF, previous direct await/legacy behavior is unchanged.
- Local tests exercise actual CONTROL handler fake SQL+SMTP; unknown terminal
  result is stored as before and prevents second claim while the local gate
  is closed. Separate tests show cancelled blocking SMTP still active and
  known explicit reject may retain existing retry policy.
- [Review SQL](sql/wokker-provider-quiescence-review.sql) is a prospective
  common cross-process permit inventory (scope/generation/token/owner/lane;
  no raw delivery IDs, addresses, tokens or passwords). A single gate row
  serializes begin_drain and reservation; exact terminal transitions only;
  unknown blocks, killed process leaves active permanently; no TTL takeover,
  no auto-reopening, no grant or startup installation. All tables FORCE RLS,
  functions SECURITY INVOKER, PUBLIC revoked. **No runtime roles are granted.**
- Existing isolated PostgreSQL rehearsal adds distinct old/new subprocess
  clients to this exact SQL with a fake blocking provider. Old commits a
  permit; operator moves to draining; new denied; wrong owner denied. Three
  scenarios terminal, late unknown, killed owner. Only terminal quiesces;
  no scenario reopens or clears the old token. Locally repeated on a fresh
  disposable PG16 cluster (loopback high port, stopped afterward), 3/3.
  This is actual independent processes against a real DB primitive, *not*
  a live full-app old/new deployment nor proof of remote completion.

## Required integration/preflight

The primitive is deliberately not consulted by current real workers. Before
any future activation, reconcile exact existing durable provider claims and
actual scopes; make both **old and new** deployment images use the same
verified account/group scope, common admission and exact fenced owner
before provider I/O. Old code which doesn't consult the new primitive must
be proven stopped before initializing a first scope. Do not equate an
empty new table with no old outstanding provider calls. Commit admission
and actual delivery claim with a reviewed atomic contract (separate DB
transaction must not yield a send without permit); unknown user/role/source/
remote completion and restart remain blocked, never clear from readiness or
lease expiry. SMTP/FCM/iOS receiver success requires explicit provider
receipt classification; a local thread returning after caller cancellation
cannot silently mark a claim sent. Constrain and audit dedicated minimal roles,
database/owner/RLS, functions, grants and actual existing table privilege
boundaries before wiring; backup/restore and migration/rollback rehearsal
are separately required. No runtime default role, provider account or secret
invented. No DDL executed on production. No activation of overlap or either
runtime flag from this document.
