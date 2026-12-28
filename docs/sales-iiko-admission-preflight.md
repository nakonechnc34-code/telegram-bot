# Sales iiko admission preflight (isolated diagnostic, default not wired)

This is the next **read-only evidence contract**, not an admission gate, source
reader, permission or release recommendation. It is independent of the existing
#708 → #763 → #764 → #766 → #767 guard stack (also in #774). It does not duplicate
their guard, migrations, transport, pacing, quota or scheduler. Main
`3a3c851ec061061d398b289f7682d5bb8fc66300` includes the saved-hour Sales #759
behavior. That code deliberately does not reorder totals or infer missing hours.

## Entry and exact local evidence

`utils.sales_iiko_admission_preflight.inspect` accepts a caller-owned
RealDictCursor in **READ ONLY REPEATABLE READ** with statement timeout 1ms–2s,
lock timeout 1ms–1s. The caller must always roll the transaction back. No
connection factory, startup flag, UI route, provider import, credentials,
advisory lock, INSERT, UPDATE, DDL, claim or retry is provided.

Only an already independently authorized operator may acquire the actual
proposed dedicated preview role and database. Pass those expected names,
one approved point, one closed Moscow day, exact existing mapping digest,
approved account UUID and immutable serial policy digest privately. They
are not returned or logged. Current role must equal session role and expected
role; no superuser, bypass RLS, create role/database, replication, reserved
role, direct membership or database/schema creation/ownership/grant option.
Exact effective search path is pg_catalog then public, no temp schema.
Catalog checks fixed regular tables, actual SELECT access on needed columns,
table ownership, grant options, excessive write privileges on those relations
(including column grants), and guard RLS. This is a narrow restricted-role
candidate check, not an audit of every DB object, writable policy, triggers,
foreign connections, public API exposure or complete deployment. Positive
guard table write privileges are at most a candidate, not signoff.

The module reads only Boolean EXISTS of stored point/integration metadata,
verified mapping, optional requested-day reference and saved snapshot with
observation time/fingerprint, plus existing account hold and global Sales
schedule state. No revenue rows, receipt IDs, names, credentials or email are
returned. Snapshot fingerprint must match the canonical current worker format: revenue SHA alone,
revenue:metrics, revenue:metrics:channels, or confirmed-empty:revenue:metrics;
all components are exactly 64 lowercase hex characters. No digest is returned.
This is shape and observation metadata only, not checksum reconstruction or freshness.
A stored row is **not live source proof**; a missing reference or
snapshot is not zero. Any legacy schedule running (even expired) or pause,
missing scope, invalid ACL/mapping stops. Missing guard relations are
distinguished from permissions failure before attempting any guard query.
Source/dependency RLS-active roles stop before reading data, because
incomplete visibility cannot prove no old running worker.

New guard schema is still the separate #767 design. If those exact relations
exist in a separately authorized future environment, scope/policy, pacing and
active/uncertain permits are read as *visible-only* support for diagnosis;
a positive blocker stops. A negative result under RLS never proves absence.
For an account with an RLS-hidden permit the diagnostic deliberately reports
`guard_visibility_unverified` even if visible results otherwise look quiet.
Do not add permissive policies or bypass RLS just to pass the diagnostic.
The read-only snapshot is neither an atomic lock nor reservation: another
worker can start the instant after it was observed.

Every result always contains `allowed:false`, `live_source_verified:false`,
`exclusive_owner_verified:false`. No local result grants a provider request,
future claim, role install, schema migration or feature activation. Fixed
statuses and aggregate booleans only; no raw exception strings.

## Independent stop gates before a future separately approved pilot

1. **Actual restricted runtime role:** verify exact main/candidate, actual
   sync/async connection identity, least privilege across all DB objects,
   verified RLS/ACL/default grants and scope-specific policy, required minimal
   UPDATE/INSERT and rollback on isolated PG17, then separately approved
   migration/provision. A catalogue candidate here is not that proof.
2. **Exclusive owner:** complete actual inventory of *every* internal/external
   iiko account consumer (Sales sync/history/resync, rating, roster,
   attendance, manual metadata and external cron/clients). Establish exact
   account scope and each trusted transport. Independently prove old processes
   retired and remote in-flight work completed (local timeout/kill/health and
   no visible running rows do not prove that). Only durable serialized
   admission from the same account scope after confirmed commit permits a
   later trusted read; preserve unknown permits, no TTL takeover.
3. **Real source evidence:** only after gates 1/2 and separate authorization
   invoke the existing one-point, one closed-day receipt channel check with
   independent hourly totals. Require exact matched date/restaurant/payment
   grouping, all expected buckets and independent hourly counts; actual
   provider response completeness, exact trusted response marker, valid
   receipt identity (not OrderId) if attribution is needed, no 429/Retry-After,
   no guessed unknown hours. Determine actual channel coverage without
   changing total check count, turnover, discounts, permissions, history,
   Excel, scheduling or account frequency. No production iiko call has been
   made in this draft; the actual source remains unverified.

Tests: `tests/test_sales_iiko_admission_preflight.py`, isolated PG17 only.
Actual existing source-table migrations on a disposable DB, exact restricted
login and role/column grants, actual stored metadata and rollbacks, actual
legacy running/hold, RLS visibility and a minimal *catalog-shaped* synthetic
guard fixture (not #767 DDL provisioning/ACL proof). Tests use no network
to iiko, production DB, app runtime or external provider.
