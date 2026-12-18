# Wokker notifications candidate: NOT deployable

Combines the unchanged direct credential adapter (#410), selection (#411),
durable state (#412), disposable transaction probe (#413), and bounded
Firebase transport (#414) on main 4f949260. No runtime entry point is installed.

## Release blockers

| Source | Existing consented/authorized scope | Gate before production |
| --- | --- | --- |
| Schedule | Current publication, primary restaurant, assigned shift manager | Validate cross-restaurant replacements and publication switch against actual ownership; never notify a draft or superseded revision |
| Orders | Successful insertion, current active TU of the specific restaurant | Verify responsibility transfer, cancellation and repeated saves with PostgreSQL |
| News | Published, current role/feed visibility and restaurant restriction | Verify scheduled publish timing and unpublish between stage and send |
| Medbooks | Only active authorized HR and actual expiry | Design/review bounded periodic scan, begin with a silent baseline, validate exact Moscow/UTC semantics; never disclose medical data |

Legacy pilot logins intentionally remain unchanged. Reject enabling employee
scope until there is an explicit opt-in route with active account and role
checks, an agreed policy for multiple registered devices, and tested revocation.
The fixture selects a paged Cartesian candidate space; measure query plans at
representative volume and replace it before wiring a production dispatcher.
The disposable probe hard-fails outside dedicated CI PostgreSQL; do not turn
that probe into a production runner by relaxing its DSN guard.

## Migration and rollback gate

1. Confirm schemas and live PostgreSQL version without reading employee rows,
   privileged settings or secrets. Check backups and rehearse restore on an
   isolated copy with equivalent schema before touching runtime; record exact
   verified backup timestamp and restoral outcome.
2. Review native push tables, outbox, claim and delivery dependencies in that
   order; stage the migration against throwaway PostgreSQL and confirm counts,
   constraints, indexes and both rollback and no-provider startup. Don't apply
   draft SQL directly to production or remove existing tables on rollback.
3. Review a separate default-off production runner and backpressure, no
   locks across provider I/O, maximum worker scope, expiry/no-duplicate
   policy and redacted metrics. Apply schema and runtime separately with
   explicit approval, all switches off. Check app and DB health after each.
4. Only then add a dedicated Firebase service identity in the platform's
   protected secret store and check exact project permission and outbound
   HTTPS. Test one approved real opt-in Android user and verify generic
   lock-screen hint and reauthorization on open. Do not mix with OTA release.
5. Rollback: stop worker and disable source switches, revoke Firebase
   credential and remove injected secret through approved operator paths,
   preserve durable status/claim rows so an uncertain send is not replayed,
   and restore database only if an actual DB incident warrants it.

## Manual worker draft

An unwired default-off `run_once` primitive now processes one expressly
selected event and at most twenty outbound attempts. Candidate scans use the
users primary key (restaurant-scoped sources additionally benefit from a
reviewed `users(restaurant_key,user_id)` index) and session joins use
`web_sessions(user_id,token)` and the existing device session-key index.
Confirm indexes against the actual schema and verify EXPLAIN bounds before
rollout; do not assume production query performance from a tiny fixture.
A terminal pagination cursor means the account scan reached the end, not
that due durable rows are empty. No service is scheduled.

One account/event is the dedup boundary. This draft suppresses dispatch with
zero or multiple active opted-in devices. Legacy rows expose session expiry,
not trustworthy registration order. Do not invent dates: to support latest
device selection, migrate an explicit server registration sequence/time and
require fresh device enrollment/opt-in before using that order. No token or
session value may be logged. For the first actual operator run, use one
verified opted-in device and explicitly approve the target event, configuration
and backup/restore separately. No operator can run this through a public route.

## Supervisor draft (not started)

A default-off worker cycle now selects one eligible event without a hand-entered
ID, advances an event cursor and stores per-event account paging state, and
attempts at most two deliveries. A separately committed generation lease allows
one active runner and rejects stale sends; no lock survives into provider I/O.
Only Schedule, Orders, and News can enter this selector, even if an operator
misconfigures the Medbooks source flag. The Medbooks deadline, timezone,
silent-baseline and scanner review remains a separate release blocker.
A cycle is not a running schedule; deployment wiring still requires separate
approval and first-device verification, and has not been installed.
