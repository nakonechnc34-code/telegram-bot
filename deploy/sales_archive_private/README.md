# OFF · bounded archived Sales source and private grouped reader

One independently approved active non-office restaurant key and one
completed Moscow business day. Existing protected restored PG17 and
independently verified archived workbook, accessed only by the reviewed
root-local peer read-only operator. No source grant/DDL/migration or
source mount in reader, current iiko, Telegram, background refresh or
public entry. This is a genuine historical archive seam, NOT current
Sales or the full original dashboard.

#927's historical model needs source-side triggers on sales_records,
sales_iiko_snapshots and sales_order_type_settings, immutable
epoch/day revisions, complete comparison window and the same PG
snapshot across reader and normal HTTP. Its exact SQL is laboratory
only: do NOT install on restored source. #948 mobile DTO consumes
native directory/role and comparison, checks/discount coverage,
raw records, current mapping, plans and rating. Restored migration
parity proves retained snapshot, not source iiko completeness. One
prior #958 file/day proof cannot certify every historical date.

This stage admits only HISTORICAL_FILE_GROUP_MATCH_ONLY (#957/#958/
#969). Exact selected retained hour×payment group counts/amounts.
Any present or tombstoned iiko snapshot, missing archive file, bad
label, multiple imports or changed groups HOLD, not legacy fallback.
No replaced records, raw employee/item data, password verifier or
credential read. Negative payment groups allowed; no invented zero.
Retained row counts are NOT checks; checks/discounts remain null.
No reclassification into present-day channels or comparison/plan/rating.

## Source catalog preflight and export

Catalog-only RR READ ONLY probe checks exact protected source system
ID/database/version, no TCP, socket/data-dir identity, role, required
public tables/column types and actual PK/validated FK per migrations
002/036/040. Outputs only enum, no app rows. The same predicate is
rechecked inside the grouped source transaction before owner/business
queries. No schema repair on failure. Existing #969 protected arm
manifest and fresh independent owner authority/consent mandatory even
for this preflight; restored role alone not current authority.

The extension wraps exact #958 generated SQL and #969 identity/owner
guard, adds one aggregate JSON line ONLY after successful original
FILE_METADATA_ONLY exact-path result, in its same RR READ ONLY
transaction. The first two unchanged private lines go through the
unmodified isolated #958 workbook parser; group sum/count/hash must
equal its independent file proof. Protected ZIP inode and SHA before/
after. Output root600 aggregate on approved no-swap private tmpfs,
no business values printed or sent. Separate publication required.

After fresh operator approval, exact #969 prior local #963 source-build
receipt/images and protected archive evidence, fetch public code into
a NEW private checkout, no token:

    git init -q private-archive-groups
    cd private-archive-groups
    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 \
      git -c credential.helper= fetch -q --no-tags --depth=1 \
      https://github.com/nakonechnc34-code/telegram-bot.git "$REV" \
      6d8bdf865840901a5e172ee8e0f388fc56e533fd \
      b1fff8240fe9a9fed96bae13be64dde287be0ff6 408b20749588421b05079c34875a5da818aff93f \
      c38418a3a908f80a6838cb773ed09adb0ed46704 362a7bbef172778c4fbb62618fc9967838f45ade
    git checkout -q --detach "$REV"
    sudo unshare --net -- python3 -I deploy/sales_archive_private/operator.py \
      --preflight "$EXACT_PRIOR_PRIVATE_ARM" "$EXTERNAL_ARM_SHA"

Expect ARCHIVE_SOURCE_SCHEMA_OK_CATALOG_ONLY. This is not permission
to export. Missing/expired receipt or changed source HOLD. Only after
owner's explicit one-point/day grouped export scope:

    sudo unshare --net -- python3 -I deploy/sales_archive_private/operator.py \
      --export-reviewed "$STATE_963" "$REV" "$EXACT_PRIOR_PRIVATE_ARM" "$EXTERNAL_ARM_SHA" "$NEW_ROOT600_OUTPUT"

New file in root700 private directory directly under /dev/shm, no
swap. Exact prior #969 offline overlay/parser transport, no new
registry/pip/keys. Enum ARCHIVE_GROUP_PROJECTION_PREPARED_HOLD_PUBLICATION
plus SHA, not data. No existing file overwritten. Actual operator
commands have NOT been run on VPS or real archive.

## New separate projection and reader

After different explicit publication permission, provision a fresh
separate PG17.12 archive candidate database sales_archive_groups_private
through reviewed privileged operator (NOT the existing restored DB).
Review projection.sql and private Unix peer HBA/ident + identity/ACL.
No TCP, no PUBLIC/other database CONNECT for roles. One-time writer
LOGIN with column INSERT only, and reader peer LOGIN with SELECT only
on fixed security-barrier view. No startup DDL, no current source.
Fixture database/class separate, cannot relabel synthetic as actual.

Externally pin canonical root/private binding JSON format
PRIVATE_ARCHIVE_GROUP_BINDING_V1; source_sha256 (sealed proof),
approval_sha256 (independent publication receipt), source_class,
restaurant, day, amount, group_sha256, revision, group_count,
expires_at, database, database_oid, socket_dir, port, device, inode,
owner_uid. Actual class RESTORED_FILE_ARCHIVE_V1. Exact identities
and values originate from independent local reviewed proof, not
whatever happens to be connected. Publication receipt format
ACTUAL_ARCHIVE_GROUP_PUBLICATION_V1, source_class, source_sha256,
group_sha256, revision, restaurant, day, amount, principal,
target_database, target_database_oid, approved_at, expires_at,
actual_approved=true, owner_authority_receipt_sha256. Strict lease
<=30 min, before original arm expiry. No fake booleans. Reader sees
only its exact private binding, no source path, workbook, principal,
portal verifier/cookie or credential.

Run exact reviewed public code within separately qualified target
operator/reader container (only target socket, no source or external
network). Minimal reader needs only psycopg2-binary pinned #963/#1003
wheel and pure common.py + projection.py. One-time materializer under
dedicated peer writer, read-only mounts of independently pinned
binding/proof/approval:

    python3 -I -B -c 'import sys;sys.path.insert(0,"/lab");from deploy.sales_archive_private.projection import main;raise SystemExit(main())' \
      --load-once /bindings/projection.json "$BINDING_SHA" /bindings/proof.json /bindings/approval.json

It validates exact source proof and separate approval and inserts
one binding plus groups atomically. Duplicate/mismatch HOLD. Successful
insert NOT read authority. Separate privileged target owner executes
exact revoke_writer.sql on this new database only, after independently
checking count+digest and actual binding/identity. Writer becomes
NOLOGIN and loses CONNECT/INSERT. Then reader peer UID (no proof,
approval or auth files) checks:

    python3 -I -B -c 'import sys;sys.path.insert(0,"/lab");from deploy.sales_archive_private.projection import main;raise SystemExit(main())' \
      --verify-read-only /bindings/projection.json "$BINDING_SHA"

Expect ARCHIVE_GROUP_READER_OK_HISTORICAL_ONLY, no values in console.
The reader function returns approved archive-only groups in memory
to a future private IPC adapter. Role, no cross DB CONNECT, read-only
RR, exact expiry/key/day/revision/group SHA/group count/total, writer
revoked verified. No native HTTP dashboard or current path fallback.
Prior #1003/#1007 current-only portal remains untouched. Next reuse
its verified central authorization before/after IPC for one
historical panel explicitly labelled "Архив перенесённых данных";
never fabricate timeline/checks/discount/plan/rating or source
completeness. Rolling 7/30/90 days and independent comparison need
separate approved per-day evidence and historical DTO parity.

Synthetic CI: exact source migration DDL and catalog-only probe,
original XLSX parser isolated, same-RR group capture, changed same-total
groups/tombstone/wrong owner/schema HOLD, distinct target PG17 peer
LOGIN, one-time insert then writer revoke, exact reader/ACL and
changed group digest HOLD. Real archive, authority, projection and
UI integration are NOT proven.
