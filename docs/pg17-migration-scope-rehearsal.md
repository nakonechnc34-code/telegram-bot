# Synthetic PostgreSQL17 migration scope rehearsal (HOLD for real cutover)

Extends the existing #880 two network-none PostgreSQL clusters and authenticated
TLS / age backup fixture. #883 separately proved representative application
bootstrap/login under a non-super operator and scoped runtime; it is not a
full restore. All new rows are synthetic. Neither test is production readiness.
No live database, VPS, DNS, roles, keys, file content, provider, or migration
is contacted/changed by these tests.

## Required preflight and reviewed scope
- On approved source access use the **session pooler port 5432 with verify-full**
  (IPv4 when direct endpoint IPv6 unavailable). Pin CA/host/db/role; dedicated
  0600 service file rather than putting secrets in argv, GitHub or chat.
- Fresh catalogue-only inventory of PostgreSQL version, database encoding,
  exact locale/provider and ICU collation version, relation/sequence/large
  object scope, extensions, ownership, explicit/default/column ACL, role
  attributes/memberships, RLS policy/force, function identity/owner/search_path/
  definition hashes, triggers, types, indexes, constraints and dependency graph.
  Check app source for dynamic/managed references; a catalogue dependency scan
  alone is insufficient. Verify managed Auth, Storage, Vault, Cron, publication
  and external providers separately; omitted definitions/objects must have no
  required app dependency or retained records.
- Reviewed candidate namespaces: public, wokker_push_policy,
  wokker_push_runtime, wokker_stoplists_plan, wokker_vendor_reviews,
  wokker_yandex_acl, wokker_yandex_collector, wokker_yandex_health,
  wokker_yandex_ratings. Extensions are separate pre-provisioned compatible
  packages, not blindly copied cloud internals. No auth/storage/vault/realtime/
  managed platform schemas, global roles, password hashes, or broad anonymous
  cloud grants copied blindly. Restore roles named in required app grants/
  ownership/RLS with fresh secure credentials where LOGIN required. In this
  fixture seven feature-role names/flags remain identical; a source powerful
  owner is represented by a separate NOLOGIN fixture owner, not the new primary
  runtime. Actual owner mapping must be reviewed before real restore.
- PG17 same-major toolchain; target created with TEMPLATE template0, UTF8,
  LOCALE_PROVIDER icu, ICU_LOCALE en-US. Check database's recorded and actual
  collation versions; differing ICU versions are a HOLD for semantic sort and
  uniqueness comparison, not a reason to fake the version. Fresh indexes
  must build and all collated unique constraints validate.

## Backup and restore rehearsal
- Source app closure dumped custom format while preserving owners and ACL
  records, streamed directly to authenticated age ciphertext. No real data,
  source secrets, plaintext dump or owner password passed to runtime.
- Exact synthetic TOC policy rejects missing/extra objects, unknown owners,
  managed schemas, broad archives, or unexpected record types. Production
  requires a fresh reviewed allowlist/TOC, not this fixed fixture parser.
- Explicit normalization manifest preserves seven feature-role grants at
  schema/table/sequence/function/column/default ACL level, excluding implicit
  owner and source public/anonymous cloud grants. The specific ACL records
  in reviewed restore TOC are commented out only after an allowlisted
  replacement manifest exists; never use repository's no-owner/no-acl backup
  scripts alone for this migration. Restore to a new verified empty database
  with --exit-on-error --single-transaction; no skipping restore failures.
  Deliberately narrow grants for new legacy runtime are separate from source
  feature ACLs. Actual all-route grant manifest remains a HOLD.
- Catalog fingerprints, policy expressions, roles/attrs, explicit/default/
  column privileges, sequence last values and aggregate synthetic rows,
  function definitions/owners and constraints/index state match. Positive
  and negative TLS role scenarios prove no direct private data/DDL/owner
  membership in primary runtime, no false delivery/unknown replay, and actor
  RLS behavior. Tests create and use only synthetic credentials.
- `/data` is separate from logical PG backup. Source real mount must be
  inventoried under explicit permission, with DB attachment references,
  hashes, size, permissions/ownership and consistency boundary. Copy exact
  approved uploads/operational records, not arbitrary stale PID/lock files
  or blindly reset queue checkpoints. Use client-side authenticated encryption
  to a separately controlled Russian-region backup, key held separately
  from VPS, retention and restore periodically tested. Fixture encrypts
  synthetic archive independently; verifies manifest, wrong-key failure,
  unknown/stale file and symlink rejection, and empty independent restore.

## Production cutover gates (no execution here)
1. Confirm backup+restore plan, disk/WAL/archive/image headroom, exact target
   role mapping/ACL/default ACL and runtime settings; HTTPS/DNS and provider
   permissions must be independently verified. All workers remain OFF on target.
2. In explicitly approved maintenance window, freeze source writes and ingress,
   quiesce all source workers and in-flight delivery claims (unknown attempts
   remain unresolved, never resend blindly). Obtain final consistent snapshot
   of DB and approved /data. Encrypted transferable data stays only in approved
   Russian destination; no cloud-thread artifacts. Measure actual duration.
3. Restore independently, exact source/target catalogue and aggregate parity,
   sequence next-value, referential integrity, attachments, application real
   route smoke (login/password/session revoke, Control PDF/photo, Sales,
   schedule/timesheet, stoplists, review/notification ledgers); startup
   migrations OFF and external senders OFF. Only authorized manual DDL/role
   provisioning with separate operator credentials. No dual workers.
4. Switch only after owner approves exact cutover. Before first target business
   write, failure permits return to unchanged source. After first target write,
   do NOT point back to stale source: stop writes/workers, preserve target and
   reconcile all new data and unknown attempts or approved forward recovery.
   Do not delete/retire source until independent restore and retention/cleanup
   explicitly validated and approved.

No CI result is a substitute for actual authorized target restore, real network
or provider verification. This test remains a draft.
