# Historical identity proof persistence — OFF, no duplicate binding

The separately approved #993 owner credential bundle stores the actual
existing three values and original random binding only once, encrypted at
rest. Historic #985 proof and #988 diagnosis currently live in volatile
tmpfs. Before reboot, preserve only exact original manifests, authority and
provider/gate/cutover/consent references, fingerprint **digests**, and the
sanitized durable diagnosis. Never retain credential values, another
binding, a prior token, grant SQL, relay order, raw source response or reports
in the archive. Root-only LUKS2 same mount, atomic no-overwrite publication.
This does not change any ledger, send a provider request or approve future use.

Exact independently reviewed script and #993 operator source pins required;
all command inputs below are paths and existing proof hashes, not credentials.
Use closed network namespace and retained actual prior proof/diagnosis:

```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$archive_script" --retain \
 "$verified_993_script" "$encrypted_mount" "$luks_uuid" \
 "$previous_proof" "$previous_arm_sha" "$previous_fingerprint_sha" \
 "$previous_diagnostic" "$previous_diagnostic_sha"
```

Record only the resulting **index SHA** independently in the protected
operator checkpoint. Expect
`PRIOR_EVIDENCE_ENCRYPTED_PRESERVED_NO_DUPLICATE_BINDING <index SHA>`.
Existing root archive/unfinished stage is a HOLD, never overwrite. All prior
raw files remain untouched. No reboot until this marker verified.

After reboot, if independently needed, verify the encrypted mount and storage
receipt still match #993 and reconstruct only exact proof files into a new
private tmpfs directory; no new scope or authorization is created:

```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$archive_script" --restore-proof \
 "$verified_993_script" "$encrypted_mount" "$luks_uuid" "$independently_saved_index_sha" \
 "$new_proof_under_dev_shm" "$new_diagnostic_under_dev_shm"
```

Expected `PRIOR_EVIDENCE_RESTORED_PENDING_ISOLATED_BINDING_NO_PROVIDER`.
To reconstruct original volatile binding without a second persistent copy,
use the existing verified collector image/UID10011 network-none, rootfs
read-only, all caps dropped, no new privileges, no Docker socket, core0,
swap0, log none. Bind **only** original vault credential file read-only to
`/vault/credentials.json`, the new tmpfs proof directory to
`/qualification`, this exact public script read-only into the container.
No admission socket or business database mount is needed. Use sanitized
environment via `/usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin LC_ALL=C`
and `python -I -B /verified/identity_prior_archive.py --extract-binding
<original-arm-sha> <original-fingerprint-sha>`. This validates original two
HMACs in that isolated UID10011 process and creates only the original random
binding in private volatile proof, never printing or copying actual
credential values beyond the one encrypted vault. Expected
`ORIGINAL_BINDING_RECOVERED_IN_PRIVATE_TMPFS_NO_PROVIDER`.
Then use later separately authorized continuation with exact restored proof
and diagnosis paths. No automatic start, reset, rotation or provider use.

Synthetic CI creates real disposable LUKS2, demonstrates archive pin and
no binding/credentials in archive, simulated loss of original tmpfs proof,
exact recovery, read-only per-file bind and UID-only reconstruction, wrong
pin/overwrite refusal. Actual prior archive on production VPS is not
performed by this draft.
