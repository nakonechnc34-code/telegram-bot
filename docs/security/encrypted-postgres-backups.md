# Encrypted PostgreSQL backups (optional staging rehearsal)

The existing plaintext backup scripts remain unchanged. The new
`scripts/encrypted_postgres_backup.sh` wrapper uses the standard age format
and native X25519 recipients. Install a supported age release on a trusted
Linux host and verify its provenance. Never use a production restore target.

## Key handling

An authorized operator generates a key in an operator-owned directory (0700)
outside the checkout and backup location, using `age-keygen -o` with a new
private identity file (0600 or 0400). Obtain the public recipient with
`age-keygen -y`. Keep the identity in separately secured recovery custody;
do not include it with backups, publish it in CI artifacts, or commit it.
Preserve old identities until all archives encrypted to them have expired.
The backup host only requires the public recipient.

## Backup and disposable restore

Set DATABASE_URL through the approved environment; set BACKUP_DIR to a private
directory (0700) outside the checkout and BACKUP_AGE_RECIPIENT to the verified
public recipient. Execute:

    bash scripts/encrypted_postgres_backup.sh backup

Only the encrypted .dump.age file is published to the specified backup
directory. Transfer it to approved off-site storage with access controls and
retention rules. A local file alone is not a disaster recovery solution.

For the rehearsal, set RESTORE_DATABASE_URL to an explicitly designated,
empty disposable database, CONFIRM_DISPOSABLE_RESTORE=YES, and
BACKUP_AGE_IDENTITY_FILE to the separately secured identity. Set BACKUP_DIR
to a private working directory with sufficient disk space. Execute:

    bash scripts/encrypted_postgres_backup.sh restore /path/to/backup.dump.age

The wrapper decrypts and authenticates the complete archive before invoking
the existing restore guard. It rejects a wrong identity or damaged ciphertext.
age integrity protection is not proof of archive origin: anyone with the
public recipient can create ciphertext. Obtain archives only from trusted
custody and use an independently authenticated manifest or signature if
origin authentication is required.

Plaintext dump and decrypted restore data are temporarily present in an
operator-private working directory; use an encrypted local filesystem.
Normal exit removes temporary files, but abnormal termination or storage
snapshots may retain plaintext. Cleanup is not secure erasure. Older plain
backups are not converted or removed automatically. This wrapper does not
replace medical document encryption key retention.

## Verification and release

Quality and security CI creates disposable age identities, checks the
encrypted archive, rejects a wrong key and a truncated archive, restores
to an isolated PostgreSQL database and compares representative table rows.
The test uses synthetic data. Do not equate synthetic CI with verified
Production recovery, key custody, archive authenticity, or off-site storage.
Record the exact successful commit and a separate staging recovery result.
No Amvera configuration, production data or backup schedule is changed.
