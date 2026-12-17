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
