# Migration transport rehearsal: test only

This draft is not deployable. It does not contain a production uploader,
provider credential, live source endpoint, app startup hook, or permission to
export. It adds a disk-backed mock multipart contract around actual age and
disposable PostgreSQL 17 streams. Fixture chunks are deliberately scaled to
64 KiB; the real S3 minimum nonfinal part is 5 MiB. The multipart endpoint and credential-scope checks are synthetic comparisons.
Separate loopback HTTPS tests verify actual TLS CA, hostname and peer pin
before a request; **real provider TLS and IAM are not verified**.
No app schema/ACL restore claims are made here: the separate #880 rehearsal
covers the exact schema/ACL contract, and #896 covers metadata-only source
filesystem inspection.

## Operational plan; execute only after individual approvals

1. Confirm source Amvera actual outbound HTTPS by no-auth HEAD to the official
   Russian object storage endpoint in an authorized source-runtime context.
   The target VPS public HTTPS request succeeded; source egress is not proved.
   Do not route PostgreSQL through another port or tunnel. The target's direct
   source-session-pooler DNS worked but no-auth PostgreSQL TLS timed out.
2. Confirm total /data counts and byte estimates, free source/target capacity,
   exact source app schema/role/dependency inventory and owner-approved
   independent backup. Select private Russian object storage, explicit
   retention/versioning/immutability, and one-use least-privilege access.
   Avoid a public bucket or publicly shared signed link. Keep the age private
   identity outside the source runtime and separate from the target live
   database. No source secret may be printed, transmitted through chat, or
   saved to the repository.
3. Build and independently review a separate pinned maintenance image with
   PostgreSQL 17 pg_dump, an audited age binary and a narrow HTTPS object client.
   Use the **original** Amvera project only, because a separate project cannot
   mount original /data. Official Docker run configuration supports this
   shape (illustrative, intentionally non-working until exact image reviewed):

   ```yaml
   meta:
     environment: docker
     toolchain:
       name: docker
   run:
     persistenceMount: /data
     command: /opt/migration/one-shot
     args: ""
   ```

   Confirm current Amvera syntax and singleton/termination behavior, volume
   mount and available app port before the change. The reviewed entrypoint
   must explicitly reject unexpected arguments/configuration, never import or
   start WOKKER, workers, scheduled senders, migrations or old application
   endpoints. Fixed phase/health status is allowed only if required by the
   provider; no credentials, filenames, source rows or file manifest in logs.
   After success or failure, hold a terminal maintenance state with no further
   export attempts (or explicitly stop via owner); do not rely on process exit
   as a scheduler, which could trigger automatic restart. Check the durable
   opaque attempt marker before any work.
   Do not execute this sample: the entrypoint does not exist in this branch.
4. After explicit owner-approved outage, freeze all relevant writes and wait
   for actual worker shutdown and durable receipt/attempt reconciliation.
   Keep the source unchanged. Read existing source DSN only inside the
   already-authorized source process, validate exact host/port/database/role
   and CA, and provide libpq credentials via a private ephemeral 0600
   pass/service file; no argument/log/env dump, no extraction to another host.
   Use one PG17 custom dump session and the nine reviewed WOKKER schemas only.
   Recheck managed-schema dependencies and exact restore ACL plan before
   starting. Stream stdout directly through the age recipient, then upload
   ciphertext; do not retain plaintext dumps on source disk.
5. Separately stream an archive of the approved /data scope plus a manifest
   of file paths, sizes and hashes (the manifest itself encrypted). Hold
   the source freeze. Use fd-relative no-follow traversal, reject symlinks,
   foreign/nested mounts, file type/directory races and changed content; no
   blind traversal of unknown operational markers. Do not copy browser
   profiles, runtime secrets or unreviewed names. Preserve required durable
   uncertain work/receipt markers according to their code contract.
6. Real upload design: bounded memory (e.g. 16 MiB part, small fixed queue),
   hard aggregate bytes/part-count/time limits derived from inventory; verify
   exact endpoint/CA/server identity, no redirects or ambient proxy/credential
   fallback, private bucket and opaque immutable run prefix. Separate writer
   and reader identities; storage.uploader is NOT write-only. Use reviewed
   STS/policy/bucket deny rules and no broad ACL; explicitly verify multipart
   Create/Upload/Complete/Abort/ListParts conditional behavior, IAM and
   effective overwrite protection on a synthetic test bucket before real
   export. Require versioning/immutable version receipt and independently
   tracked ciphertext byte count and SHA-256. Successful producer and age
   exit are mandatory **before** Complete. A known pre-completion failure
   may be explicitly aborted; any uncertain part/abort/completion outcome
   must halt and reconcile via independent operator, not blindly retry,
   re-upload, overwrite or mark complete. Retain one durable opaque run ID.
   The mock tests only known local pre-completion failure and ambiguous
   completion after store commit; real network uncertainty remains untested.
7. Target retrieves exactly the immutable version from private HTTPS using
   independently scoped read permission; verify byte count, SHA-256/version
   before decryption. Restore into an isolated PostgreSQL 17 database with
   exact locale/extension/ownership/ACL/RLS and sequence/constraint parity
   from #880, plus actual application read-only smoke tests. Verify archive
   manifest and attachments in a separate directory with safe extraction.
   Restore independently once using the backup and offline key. Source and
   target workers must never run together. Rollback before target writes
   can restore original service; after target writes begin, preserve and
   reconcile target state before any rollback. Turn on the new service only
   by separate owner approval.

References (official):
- https://docs.amvera.ru/applications/configuration/docker.html
- https://docs.amvera.ru/applications/configuration/config-additional-settings.html
- https://docs.amvera.ru/common_questions/data.html
- https://supabase.com/docs/guides/platform/backups
- https://supabase.com/docs/guides/database/psql
- https://yandex.cloud/ru/docs/storage/security/index
- https://yandex.cloud/ru/docs/storage/operations/buckets/create-sts-key
- https://yandex.cloud/ru/docs/storage/concepts/policy

No live export, source maintenance restart, bucket purchase, credentials,
real object storage access or production data transfer is authorized by this
draft. No operational control is changed.
