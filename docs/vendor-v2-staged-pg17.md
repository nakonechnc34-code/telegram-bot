# Vendor V2 staged PG17 prototype — not runtime

Companion to the [design-only #718](https://github.com/nakonechnc34-code/telegram-bot/pull/718). No deployment/activation or production access.

## PG17 staging increment (not a release)

New staged PostgreSQL schema/roles are isolated from V1: [draft SQL](sql/wokker-vendor-v2-staged-lab.sql) and [staged Python protocol](../labs/vendor_v2_protocol.py), independently exercised by GitHub's loopback PostgreSQL 17 fixture. No application import, routes, worker, startup migration or production configuration is added. No actual control row is installed by SQL. Runtime gets SELECT on operator-seeded scope/route, SELECT/INSERT only on immutable ledger/receipt/claim/result tables under FORCE RLS, no UPDATE/DELETE, no V1 membership, policy or grant. A V1 extra policy would contradict the existing V1 exact ACL attestation. The fixture's V1 table is synthetic and separate, inaccessible to V2 runtime.

The staged protocol checks an externally supplied protected legacy seal (HMAC and pinned exact digest). It contains only stable dedup identity/witness digests and lane blockers, not migrated V1 rows, messages or receipts; V2 DB stores only the seal digest. No actual seal or signing key is supplied or generated for production. A future transition operator must prove a complete frozen V1 lineage, current source owner/scope, exact route bindings and no in-flight V1 claims; current code does not perform that bridge. Without it, control remains empty and V2 rejects. A source packet is separately HMAC-bound and freshness checked; this proves the staged boundary, not a real provider capture or mTLS adapter. An actual source transfer protocol, independent actual provider-health proof and external one-shot dispatch adapter are still absent.

Claims and delivery results are insert-only. A one-use ephemeral ticket is returned after a durable claim, never persisted as raw value. A crash before external I/O or after external acceptance but before durable result both leave attempted/unresolved. A new process cannot replay the claim or derive the ticket; even a retained ticket expires after the original 75-second result window; only an immediate actual positive exact provider response from the authorized one-shot adapter may record confirmed. Wrong/absent response records unconfirmed, not sent. The staged function does not call Telegram and the boolean indicating actual verified response is a future trusted adapter boundary (synthetic only here). Unresolved claims and untransferred backlog block their own route lane. Other independently verified route can proceed if future policy is explicitly approved. The test uses three synthetic lanes to demonstrate independence both from untouched V1 ambiguity and from a V2 crash. Actual two-territory operation remains unverified.

### Future owner exception queue

A separate owner-only exception screen should distinguish:

- **Pending, never claimed**: can request manual processing only with a fresh exact source witness/comment proof, current route and destination, same scoped authorization, one explicit owner approval bound to the exact identity/snapshot/route/short TTL, and the same atomic unique claim as automatic flow. It cannot send if the record is already attempted, unknown, sent, disappeared or stale. No manual sender exists in this increment.
- **Attempted / unconfirmed**: never automatically retry and never mark sent on a link or guess. Show unknown delivery, route/claim metadata and explicit no-repeat disposition or actual authenticated provider receipt reconciliation (if verifiable) as separate actions. Do not copy/migrate the existing V1 unknown. Any future exception policy must not affect other identities without exact lane proof. A user choosing to skip one case does not authorize skipping all future cases.
- **Confirmed**: exact provider receipt visible to the authorized operator, no retry. Storage ACK is shown independently from delivery status.
- Read-only aggregate staged exception counts are implemented; owner authorization/session, private exact list UI, manual approval HMAC, source proof freshness under actual lease, protected owner workflow and manual adapter must be separately designed and tested. Existing V1 #717 policy remains unchanged.

### Rollback boundaries

The SQL transaction is tested for wrong operator, forced rollback, exact successful installation and second-install rejection. It does not create active scope or touch V1. Once any V2 claim exists, dropping/recreating its schema or reverting to V1 binary alone is unsafe; preserve all V2 history, freeze both dispatchers and prove cross-version identity/claim fencing before any future rollback. No production migration/seed is authorized by this branch.
