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
disaster-recovery snapshot requires it. A controlled re-encryption utility and
verification procedure are still required before retiring any key.

The application currently fails closed for medical uploads and downloads if
required keys are unavailable or authentication fails. There is no malware scan
yet; signature checks only identify likely file formats. Encryption does not
replace authorization, audit, retention policy, TLS or secure backups.

Do not deploy until the migration/rotation workflow and staging validation are
complete. No production secrets are configured by this change.
