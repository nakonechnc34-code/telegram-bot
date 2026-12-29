# Source maintenance precheck (draft; no application deployment)

This isolated image is intentionally excluded from the root Dockerfile,
Amvera configuration and app startup. It requires a reviewed base digest at
build time. It does NOT implement a dump/export, storage credentials, object
write, DB write, migration, file-content read or worker. The copied inventory
scanner is the exact reviewed #896 blob
`804bbb169cdd572f7c4377fa495eeb5b2179926b`. Only fixed aggregate codes/counts
are emitted. It uses no app imports. #880 proves synthetic ACL/restore and
#899 proves synthetic encrypted bounded transport separately.

## Invocation only after actual owner approval

For a disposable synthetic environment build this Dockerfile with an explicit
`BASE_IMAGE=postgres@sha256:<reviewed digest>`. The current root configuration
is not changed here. Amvera's documented Docker config uses a path to a
Dockerfile and a scalar args string. Before a real source run, review a
separate exact maintenance image with the literal verified base digest and
version-pinned dependencies; the current build ARG has no default, and
Amvera build-arg support is not assumed. Confirm the original production UID,
read-only access to the actual volume and source configuration with the owner;
this candidate uses non-root postgres UID and refuses incomplete scan rather
than widen permissions. Original Amvera project must be used; a different
project cannot access the original /data.

Illustrative *future* configuration after the additional review (not applied):

```yaml
meta:
  environment: docker
  toolchain:
    name: docker
build:
  dockerfile: migration_preflight/Dockerfile
run:
  persistenceMount: /data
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
retry, export path, persistent marker write or API server exists. An Amvera
health probe expecting HTTP must be resolved separately before a live
maintenance run; do not assume platform will keep a terminal non-HTTP
container alive. A restarted precheck may repeat metadata/read-only checks,
never data export. Future actual export needs a separate durable opaque
attempt marker with atomic creation and no replay after uncertain completion.

Precheck-only operations: fixed /data metadata via bounded scanner; filesystem
available bytes if mount qualified; installed PG17 pg_dump and age versions
only; TLS-verified no-auth HEAD to fixed public Yandex storage endpoint
(no redirects/body/credential); source existing DATABASE_URL in-memory only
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
This precheck has no business-data mutation to roll back. Future transfer,
S3 bucket/temporary-cost approval, IAM/keys, fixed immutable object receipt,
target restoration and actual activation are separate decisions.

Official provider docs:
- https://docs.amvera.ru/applications/configuration/docker.html
- https://docs.amvera.ru/common_questions/data.html
- https://supabase.com/docs/guides/database/psql

No live source HEAD, file inventory, database session, export, storage
purchase, credential handling or Amvera configuration change has been
performed by this draft. Tests use disposable source PG17 with TLS, loopback
HTTPS and network-disabled image.
