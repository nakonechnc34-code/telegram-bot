# Owner one-time credential vault operator — OFF

This does not start the collector, contact iiko, alter any ledger/database,
create a grant, rotate an existing credential, or authorize a later request.
It is separate from the #992 continuation fixture. The owner previously typed
these three existing credentials into a non-persistent process; they cannot be
recovered from that process. This action is optional and requires separate
explicit approval to retain them on the encrypted server, plus direct native
confirmation in the private console below.

## Physical root-operated preflight and owner handoff

Before considering execution, independently verify:
- the prior identity manifest and prior fingerprint raw SHA-256 from the
  actual original approved proof/receipt; retain the exact prior proof and
  durable ledger. The old manifest is historical identity evidence, not a
  fresh provider-call authorization. Do not generate substitute fingerprints.
- the actual expected LUKS2 UUID from the previously verified encrypted
  filesystem identity, canonical root-owned mount, and absence of an existing
  credential vault or interrupted staging. The root mount must be an actual
  rw ext4 mount backed by that exact dm-crypt LUKS2 UUID, not a directory,
  bind mount, symlink or another encrypted device. No swap.
- owner authority for the same existing app and separate explicit consent
  for encrypted persistent storage. Allow only the actual owner direct
  manual entry on trusted native console, no clipboard scraping, observation,
  screenshots, transcripts or key disclosure. Mounted disk is accessible to
  privileged root; LUKS2 protects at rest, not against compromised online root.
- pin the exact operator script from the reviewed commit before invoking.

The command takes only local paths and independent pins, no credential values.
Use actual local values privately, never paste a credential into shell args:

```sh
# preflight, no prompt or write:
sudo unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C \
  /usr/bin/python3 -I -B "$verified_script" --check \
  "$encrypted_mount" "$luks_uuid_without_hyphens" "$prior_proof" "$prior_arm_sha" "$prior_fingerprint_sha"
# ONLY after separate explicit persistent-storage approval:
sudo unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C \
  /usr/bin/python3 -I -B "$verified_script" --provision \
  "$encrypted_mount" "$luks_uuid_without_hyphens" "$prior_proof" "$prior_arm_sha" "$prior_fingerprint_sha"
```

As root, `sudo` may be omitted. Require `CREDENTIAL_VAULT_LUKS2_MATCHED_PRIOR_OFF_NO_PROVIDER_NO_DATABASE`
before owner handoff. The prompt requires the owner personally to type
`SAVE EXISTING IIKO KEY`, then the three existing credentials from the registered
app, once each, without echo. Wrong or nonmatching values cause HOLD without
creating a vault: both original HMAC predicates and binding are rechecked
after input. On success the sole fixed marker is
`CREDENTIAL_VAULT_OWNER_MATCH_ATOMIC_0400_OK_OFF_NO_PROVIDER_NO_DATABASE`.
After success the operator exits with no network route, no child collector
and no in-memory token retained.

A root0700 staging directory on that existing encrypted filesystem is
inaccessible to UID10011 until an atomic Linux `renameat2(RENAME_NOREPLACE)`
directory publication. The target `iiko-credential-vault` is root:10011 mode0750;
its `credentials.json` is UID/GID10011 mode0400, holds the exact binding and
existing credentials, and its root-only `receipt.json` contains only the
storage-consent metadata and prior **proof** pins (no credentials or binding).
The credential bundle is never printed or hashed to stdout. No overwrite or
auto-rotation; existing target including symlink or interrupted hidden staging
causes HOLD. A crash may leave inaccessible encrypted staging: stop and inspect
metadata only; do not casually remove/retry until independently reviewed.
No broad backups, Git, environment variables, arguments or logs may contain
these files or their contents. Memory uses native Python with swap and core
dumps disabled; no claim of erasing immutable strings before process exit.

## Separate later credential use

Not implemented in this candidate. Only after separately approved scoped
continuation, bind **only** the exact credential file read-only into the
existing hardened dedicated UID10011 worker, not the vault or business
database. Check schema/ownership/permissions/no symlink and recompute both
HMACs in that isolated worker against independently pinned current arm and
existing grant; never feed into shell/env/argv. Binding remains exactly the
same and survives reboot encrypted; original prior proof and durable attempt
remain intact. Do not publish, broaden scope, use expired authorization or
reuse previous JWT. No scheduler. Separate owner-approved rotation/revocation
if the actual key is changed.

Synthetic CI uses a disposable real loopback LUKS2/ext4 filesystem, closed
network namespace and native PTY input with only fixture values, verifies
wrong device/manifest/fingerprint/binding/refusal/no TTY/mismatch before write,
existing directory/symlink/staging refusal, correct collector-only ownership,
ordinary UID denied, no overwrite and no leaked credentials in PTY output.
Physical actual vault execution is not performed by this draft.
