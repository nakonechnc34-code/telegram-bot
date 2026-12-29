# Source maintenance precheck (draft; no application deployment)

This isolated image is intentionally excluded from the root Dockerfile,
Amvera configuration and app startup. The client-only Dockerfile pins the actual Debian13.8 base digest and
complete OS package manifest SHA256. The previous Debian12/age image is
rejected by audit. The minimal client alternative remains HOLD on unsuppressed
OS high advisories; profile fixture success is not security approval. It does NOT implement a dump/export, storage credentials, object
write, DB write, migration, file-content read or worker. The copied inventory
scanner is the exact reviewed #896 blob
`804bbb169cdd572f7c4377fa495eeb5b2179926b`. Only fixed aggregate codes/counts
are emitted. It uses no app imports. #880 proves synthetic ACL/restore and
#899 proves synthetic encrypted bounded transport separately.

## Invocation only after actual owner approval

For a disposable synthetic environment build this Dockerfile with its literal
Debian13 base digest (sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979).
The exact installed dpkg manifest is checked against
sha256:d7a1845849c62ed6306833b426cd919c0ca32aa6efe4ba6a1998503088fd9abc. It contains only Python, psycopg2 and CA dependencies;
no PostgreSQL server/client executable, gosu, age, Pillow or Bleach.
The current root configuration is not changed here. Amvera's documented
Docker config uses a path to a Dockerfile and a scalar args string. Before a
real source run verify independently reproduced package manifest and audit;
no unreviewed transitive package drift is allowed. Confirm the original production UID,
read-only access to the actual volume and source configuration with the owner;
this candidate uses non-root postgres UID and refuses incomplete scan rather
than widen permissions. Original Amvera project must be used; a different
project cannot access the original /data.

Exact proposed template in `migration_preflight/amvera-precheck.yaml` (not root, not applied):

```yaml
meta:
  environment: docker
  toolchain:
    name: docker
build:
  dockerfile: migration_preflight/Dockerfile
run:
  persistenceMount: /data
  containerPort: 8080
  singleton: true
  zeroDowntime: false
  command: /usr/bin/python3
  args: -I /opt/migration-preflight/precheck.py --precheck-only
```

Actual executable command in the reviewed image:
`/usr/bin/python3 -I /opt/migration-preflight/precheck.py --precheck-only`.
Require the explicit owner-approved environment
`WOKKER_MIGRATION_SOURCE_PRECHECK=1`; absent/invalid flag, default arguments
or unsupported `--export` terminate with DISABLED, no source operation.
The enabled command calls a single bounded child (25s total), emits one
aggregate result and holds inert after success or failure. No automatic
retry, export path, persistent marker write or business API server exists. A fixed HTTP /api/health responds only
{"status":"maintenance","application":false}; every other GET/HEAD is 503.
Actual Amvera probe behavior still needs confirmation. A restarted precheck may repeat metadata/read-only checks,
never data export. Future actual export needs a separate durable opaque
attempt marker with atomic creation and no replay after uncertain completion.

Precheck-only operations: fixed /data metadata via bounded scanner; filesystem
available bytes if mount qualified; installed Python/psycopg2 availability and absence of export tools; no outbound HTTP at all (owner declined paid storage; direct target mTLS
is a separate approval/fixture); source existing DATABASE_URL in-memory only
with exact approved Supabase host/project/db/port5432 and CA pin. Reject
transaction-pooler port6543, alternate hosts, unsupported DSN options,
ambient libpq overrides, source role/version/TLS mismatch. One repeatable-read
READ ONLY transaction, bounded SQL, identity and catalog-only aggregate:
exact nine reviewed app namespaces and nine separately reviewed managed
namespaces (catalog-only verified source inventory), owner-category match,
any unknown non-system schema = HOLD, relation/sequence/routine counts,
database bytes and recorded managed-schema dependencies,
foreign servers/large object metadata counts. No source table rows queried,
no DSN, role identifiers, file paths or errors printed. SQL dependency
heuristic is not proof of no dynamic dependencies; prior code review remains
necessary. If existing source is on 6543, report HOLD and seek a separately
reviewed session-pooler config, never silently change port.

Do not run the live precheck until exact release, controlled maintenance
window, all workers quiesced and old configuration rollback prepared. Capture
only the exact previous deployed image/commit/config fingerprint and flags
(no secret export). Original source stays unchanged; restore previous
approved application configuration/image with singleton protection and
verify health before resuming workers. Never run old and new senders together.
This precheck has no business-data mutation to roll back. Future direct encrypted transfer over temporary target HTTPS mTLS write-once
receiver, exact source egress/client-server certificate proof, immutable
receipt, separate owner-authorized encrypted backup on RF Windows, target
restoration and actual activation are separate decisions. No paid storage.

Official provider docs:
- https://docs.amvera.ru/applications/configuration/docker.html
- https://docs.amvera.ru/common_questions/data.html
- https://supabase.com/docs/guides/database/psql

No live source runtime HEAD, file inventory, database session, export,
credential handling or Amvera configuration change has been performed by this
draft. Earlier authorized Supabase namespace-only catalog inspection supplied
only reviewed namespace classes (not business rows). Tests use disposable source PG17 with TLS, loopback
HTTPS and network-disabled image.

## Approved temporary branch procedure (not executed)

Official Amvera Git integration supports changing the selected GitHub branch
and a normal manual Pull. Do not use Force Pull: it rewrites Amvera Git history
and deletes Amvera-only files. A separate maintenance branch can contain the
exact template copied to root amvera.yaml after its parent is proved equal to
the actual deployed source. Prepare an immediate descendant restore branch
whose complete tree equals the exact baseline source, including removal of
maintenance-only additions. This avoids relying on a backwards merge to main.
Do not change main. Before branch switch, record current project/actual build
commit/config blob/branch/replica/singleton flags without secrets, verify no
Amvera-only code, pause other releases, ensure rollback path/credentials and
explicit owner-approved downtime. Set only the exact precheck flag with
existing source secrets untouched. Use normal Pull only and verify its build
selected exact tree before expecting maintenance health. If build refuses,
does not enter maintenance, or health/aggregate is unverified, stop and
restore the descendant exact original configuration/tree; remove precheck
flag, verify actual healthy original build before resuming automation and
rebind main. Dockerfile rollback UI is not documented as supported; plan a
fresh original build, not instant rollback. If actual project differs from
baseline or rollback cannot be proved, do not install. The source child is
bounded to 25s, but image build and two provider restarts are unbounded;
reserve a controlled maintenance window (e.g. 20–30 min, not SLA), abort if
provider fails; original build may take longer. No branch switch, upload,
config change or live execution is implied by this template.

Official branch/rollback docs:
- https://docs.amvera.ru/applications/git/webhooks.html
- https://docs.amvera.ru/applications/git/secondary-origin.html
- https://docs.amvera.ru/applications/version-control.html

## Image audit gate

The first exact minimal Debian13.8 fixture (91884598, workflow 52640943944)
proved actual client image metadata scan, inert health, and nonsuper PG17
TLS/catalog. Trivy 0.77.0 comprehensive unsuppressed HIGH/CRITICAL scan
reported 90 HIGH, 0 CRITICAL, no fixed version supplied in the scan
(affected/fix_deferred Debian advisories). This is a hard release blocker,
not a claim that the findings are harmless. The image omits PostgreSQL
executables, age/gosu, WOKKER/Pillow/Bleach and avoids HTML/XML/tar/SQLite,
Kerberos negotiation and mount-helper operations in the precheck; transitive
runtime reachability and generic OS issues still require security review.
Do not approve or deploy this image solely from the profile tests. Further
migration remains HOLD until safe access, verified source mode/rollback,
and explicit risk resolution/approval.
