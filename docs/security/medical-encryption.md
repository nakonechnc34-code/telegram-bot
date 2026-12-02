# Medical document encryption rollout

Medical payloads use AES-256-GCM with a random 96-bit nonce and an authenticated
document ID, employee ID, MIME type, plaintext size and key version. Database
metadata (including examination names and employee identifiers) remains readable
and requires separate access and backup controls.

Configure MEDICAL_ENCRYPTION_KEYS as a JSON object of version IDs to independently
generated base64-encoded 32-byte random keys, and MEDICAL_ENCRYPTION_ACTIVE_KEY
as the version for new uploads. Store both in deployment secrets; never commit
key material, print it in CI, or include it with a database backup.

Before release, verify key provisioning and restore procedures in isolated
staging. Existing plaintext rows are retained by migration 035, but cannot be
downloaded by the encrypted reader. Inventory these rows and securely convert
them before enabling the release. Never add a plaintext download fallback.

For key rotation, distribute the new key alongside the old key to every instance
before switching the active version. Verify new uploads and old downloads.
Do not remove the old key while any live row, retained database backup or
disaster-recovery snapshot requires it. A staging-only re-encryption utility is available; production execution and key retirement require a separately approved and verified procedure.

The application currently fails closed for medical uploads and downloads if
required keys are unavailable or authentication fails. Medical upload and download also require a clean verdict from the configured local ClamAV scanner. Encryption does not
replace authorization, audit, retention policy, TLS or secure backups.

Do not deploy until the migration/rotation workflow and staging validation are
complete. No production secrets are configured by this change.


## Staging rotation rehearsal

Use an isolated restored database at the explicitly allowed staging host. Set
MEDICAL_ROTATION_DSN separately from the application's database configuration.
Use read-only database credentials for inspection. Never place the DSN or keyring
on the command line or in shell history.

1. Restore a backup and the matching separately secured keyring; apply migrations
   through 035. Verify representative authorized downloads.
2. Keep the old keys, add the new key and select it as active. Run
   `python scripts/rotate_medical_documents.py` for a read-only integrity check.
   Only aggregate counts are printed.
3. Stop all staging writers, confirm the restore worked and run
   `python scripts/rotate_medical_documents.py --apply --maintenance-confirmed`.
   If legacy plaintext rows were verified and approved for conversion, add
   `--allow-plaintext`. The conversion holds a writer-blocking table lock and
   rolls back the transaction on any invalid encrypted row.
4. Repeat the read-only check. Expect no remaining rotation candidates or
   plaintext rows and all rows verified. Verify original and replacement
   documents with the authorized UI. Rehearse a restore of the post-rotation
   backup with the new keyring, without removing retained backup keys.

Conversion updates only ciphertext and encryption metadata. IDs, version links
and existing audit history are retained. The utility does not delete old
backups, WAL or dead tuples; prior plaintext may remain in them. Apply an
approved retention and storage-security policy separately. A failure during
commit can have an ambiguous outcome: recheck using dry run, do not assume
rollback from the error message alone. Staging execution is not evidence that
Production was migrated.


## Non-mutating deployment preflight

After configuring the staging application environment, run:

    python scripts/check_medical_readiness.py

Run as the application service user, with secrets supplied by the existing
deployment environment, not command-line arguments. Exit status 0 requires
a valid keyring, an authenticated encryption round trip, available scanner,
known fresh signature timestamp and a clean synthetic scan. Exit 1 blocks
readiness. Only boolean outcomes are emitted by the script; do not capture
or distribute the surrounding process environment. The check does not
query stored documents, mutate PostgreSQL, verify old backup keys, or prove
that malware detection and restore procedures work on real infrastructure.
Record the exit status and exact release SHA in the restricted staging
release record, and complete the separate migration and backup rehearsals.


## Automated synthetic backup rehearsal

The Attendance PostgreSQL workflow also runs a dedicated medical backup test
against its disposable PostgreSQL service. It creates two document versions
with different random encryption keys, dumps only the isolated fixture schema,
restores it into a fresh temporary database, and checks encrypted bytes,
audit counts, version links, authorized downloads, denial of out-of-scope
downloads and rejection of the old version when its key is missing.
The scanner verdict is mocked for this database test; the real scanner has
its own CI workflow. No dump or key material is uploaded as a CI artifact.
Successful CI is not evidence that an actual staging/Production backup
and its separately retained keyring have been restored.
