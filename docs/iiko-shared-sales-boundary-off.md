# Shared ordinary iiko admission: Sales boundary, default OFF

This candidate introduces an opt-in boundary around the existing actual
`scripts/check_iiko_sales_access.py:iiko_request` entry point, with no change
to legacy behaviour while WOKKER_IIKO_SHARED_ADMISSION_ENABLED is absent/0.
No new provider paths or runtime lookups are added; the original allowlist and
transport remain. Production is **not ready for activation**.

When explicitly enabled, a dedicated verify-full TLS DSN, exact database,
NOLOGIN owner and restricted LOGIN runtime role without memberships or
extra ACL, forced RLS and exact reviewed policies are mandatory. One
owner-provisioned grant binds UUID account/revision and credential HMAC
(using existing configured appId/clientSecret/apiKey; no plaintext is stored
or printed), verified owner/shared consumer proof, bounded account, bucket,
lease, ledger limits. No grants or schema startup DDL are performed by code.
SQL is review only; role provisioning, backup and actual owner authorization
are separate. Runtime cannot update the grant or delete the ledger. Auth
inputs must exactly equal existing configured credentials: ad hoc credential
probes on the same boundary are rejected. Only tokens obtained by the
guarded authorization can be used by that process for subsequent calls
(bounded HMAC registry, 5 minutes, no stored tokens).

A committed PG permit is required before one original HTTP call. Success
returns only after exact fenced completion, and unknown/expired attempts hold
the account instead of automatically releasing it. Known 429 records the
same shared global hold including conservative Retry-After fallback; legacy
optional feedback remains as an extra guard. All new errors are fixed safe
categories. There is no auto retry. No packet scheduling or throughput/SLA
claim: ledger has explicit finite cap and no eviction until reviewed
retention/quiescence protocol. Flag toggling OFF/rollback while a lease may
still be active would bypass the gate; never toggle/restart across in-flight
calls without separately demonstrated quiescence.

Covered by this boundary: existing sync Sales card, report/OLAP, auth,
metadata, network tree, catalogue and history calls using iiko_request.
Rating/ranking uses the same boundary only where exact iiko_request path is
verified. Unadopted and activation-blocking: async roster/warm/refresh and
native attendance paths `utils/iiko_roster_network.py`,
`utils/iiko_roster_pilot.py`, `routes/schedule_iiko_network.py`,
`routes/schedule_iiko_refresh_day.py`, and any external/key-sharing
consumer, any independent direct provider probe, and actual stoplist adapter
production transport. Do not equate DB flag with proof that these consumers
share normal admission. Central token owner and real iiko stop-list permission
still require verification. Existing Sales accounting and delivery webhook are
not changed.

Tests exercise the actual Sales entry point with a mock HTTP opener and real
disposable PostgreSQL role/ACL. CI substitutes only the exact disposable
runtime DSN because the stock test PG container lacks a TLS certificate;
actual TLS authority, live credential ownership/limits, production
DB role/schema, multi-process token refresh and operational quiescence are
unverified. Shared gate tests and previous atomic outbox tests are retained.
