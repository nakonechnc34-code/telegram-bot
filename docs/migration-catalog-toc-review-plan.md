# Catalog-bound actual migration TOC review plan

Draft, no production release. The SQL below is catalog-only, the Python
validator is offline, and all execution in CI uses a disposable network-none
PG17.12 fixture. No actual source login, dump, restore, role or VPS change.

## Source manifest: owner-approved future local step

Use `scripts/migration_catalog_manifest.sql` only from a separately approved
native source session (the existing strict TLS/identity preflight is required).
It starts REPEATABLE READ READ ONLY, fixes pg_catalog search_path and bounded
statement timeout, then emits one JSON value through psql -X -qAt with
ON_ERROR_STOP=1. It reads catalog metadata, not business tables or sequence
current values. Definitions, defaults, function bodies, policy expressions,
comments and function config are hashed inside SQL; raw bodies/expressions/
comments are not returned. No role password hashes, secrets or credentials.
Catalog object names, role/ACL metadata and routine signatures are technical
private metadata: keep manifest local under restrictive ACL, do not paste it
to chat or upload to an unreviewed service. Record SHA256 and aggregate counts.

Manifest includes source PG/encoding/ICU recorded and actual version, 9 exact
app/9 known managed namespaces, owner/OID identities, ordinary tables/columns,
sequences and serial/identity dependencies, routines including composite/OUT
signatures, indexes/constraints/defaults/triggers/RLS/policies, schema comment
hash, explicit object/column/default ACL, feature role flags and memberships,
and aggregate unsupported-object/cross-managed/dependency guards. Unknown
types, unsafe security definer, grant chains/options, unsupported dependencies,
invalid index, missing owner privilege or scope changes are HOLD. It does not
assume an arbitrary schema or an arbitrary pg_dump archive is safe.

The source is still serving writes. Freeze app schema **and ACL/role/default-grant changes** while preparing the baseline; if any catalog or grant changes, regenerate and re-review the manifest. TOC ACL labels bind the object identity but do not reveal or prove the actual grant contents, so a TOC alone cannot distinguish stale ACLs. Capture the authoritative fresh catalog manifest closest to the approved archive and recheck catalog/ACL parity before promotion.
Source data parity is not established by this metadata. Final cutover requires
snapshot-aligned source/target row/sequence/semantic checks and separate /data
transfer after approved quiescence. Catalog OID matching detects stale
structural identity, not all changes to row contents or SQL definitions.

## Offline validation: review outputs only

From a verified encrypted archive, generate a pg_restore --list TOC using
native age binary stream, drain all decrypted bytes and require both exit
codes zero (see #907). Never write a plaintext custom dump file.
Take SHA256 of the trusted locally generated manifest and TOC and pass
the independently reviewed fresh counts. Example *shape*, not an instruction
to execute on live source:

```text
python3 scripts/migration_toc_guard.py --manifest /private/source.json \
  --manifest-sha256 <approved-sha> --toc /private/source.toc \
  --toc-sha256 <approved-sha> --counts '<reviewed JSON counts>' \
  --target-db wokker_restore_<approved_suffix> --output /private/new-review-directory
```

The validator binds exact catalog OIDs, object names, structural owners and
TOC record descriptions. It requires core schema/table/data/sequence/set/
routine/index/constraint/trigger/policy records; serial OWNED BY is required,
identity does not have a separate OWNED BY record. Some valid CHECK and default
definitions are inline rather than separate TOC entries; post-restore
definition hash validation is mandatory. Any unknown, duplicate, missing
required, wrong owner/OID/name, unsupported descriptor, unexpected managed
scope or unknown ACL tag fails closed. ACL/default ACL TOC rows are removed
only if they match catalog-bound object or default-role identities. The
filtered list is not a content signature: it relies on the separately verified
encrypted archive and trusted manifest and must be followed by actual
restored-catalog/data integrity checks.

Outputs are private new files, no overwrite:
- restore.toc, a bounded list of accepted structural records with exact ACL
  records commented out.
- owner.review.sql, explicit per-object mapping of source-owned app objects
  from postgres to new NOLOGIN wokker_app_owner. Public schema's
  pg_database_owner is implicit from the new DB owner. Preserve isolated
  feature owners. Owned sequences and indexes follow table ownership; verify
  them rather than attempting an invalid separate identity-owner ALTER.
  No global REASSIGN OWNED, no role creation, no blanket --no-owner.
- acl.review.sql, revoke PUBLIC grants in only the nine *new target* app
  namespaces and future app owner function defaults. Recreate exact named
  feature privileges and source grantor mapping including column/default
  grants with no grant options. Source provider cloud roles/default ACL and
  PUBLIC grants are excluded; they are not created on target. Runtime access
  that historically depended on PUBLIC execute or powerful postgres must be
  explicitly reviewed and granted narrowly, not silently widened.
- summary.json, hashes and aggregate counts, no names/values in CLI output.

SQL is a reviewed plan, not an automatic production migration command. Every generated execution plan first checks the explicit dedicated wokker_restore_* database name, PostgreSQL17 / UTF8 ICU en-US with actual collation metadata, NOLOGIN non-elevated app owner, and refuses while another target client is connected. New
target DB owner and NOLOGIN feature owners must be provisioned separately;
only a separately authorized target restore operator executes the plan in
a fresh isolated DB, no app runtime or worker connection. Do not copy source
creator ADMIN/SET/INHERIT memberships or credentials. Verify target feature
role attributes and login/operator isolation, exact catalog hashes under
owner mapping, ACL/column/default grants, RLS/FORCE and SECURITY DEFINER
search_path, sequence values from archive, actual ICU/index uniqueness and
ordered aggregate semantics. The source manifest validator itself does not
yet compare a real target manifest with remapped OIDs; actual target
verification remains a required separate step before activation.

## Synthetic proof

Pinned Debian13 PG17.12 image is the previously proven restore fixture.
The source fixture has nine app namespaces plus excluded managed namespaces,
serial and identity, app composite/OUT argument routine, ordinary trigger,
NOT VALID CHECK, FK, partial expression index, RLS and isolated owner roles,
column grants and cloud/default ACL. Actual pg_dump custom TOC is streamed
without a plaintext dump file, then the offline validator is tested against
valid TOC and negative mutations. Generated review SQL is exercised only on
a separately created disposable fixture target database. No real data,
credentials or network service are used.
