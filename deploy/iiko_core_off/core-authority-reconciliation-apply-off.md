# CORE reviewed same-account apply + read-only publication, still OFF

Use only after exact #1032 root-only review succeeded and the owner separately
authorizes this mutation and least-privilege credential publication. The
read-only candidate and prior archives are never modified. No API requests,
real organization data, app DB access, new logical account, schedule, or
collector startup is included.

Prerequisites: exact pinned #1015 operator/refresh/config/source kit;
root-only protected volume and no swap; private net namespace with only lo;
full prior index, candidate receipt and all six connectivity file hashes;
review proof less than one hour old; manifest of independent old-worker
fence evidence checked within the last 15 minutes. Configuration pin verifies
the same legacy deployment SHA and exact installed dedicated PG17.12
ledger image/volumes/socket. Existing Docker containers must be zero.

Fence file is independently prepared, root-owned mode0400/0600, under
/dev/shm. It is not fabricated by this script. Exact keys:
version=1, action=owner_reviewed_existing_core_account_off_apply_fence,
checked_at, quiet_since, fence_until, legacy_deploy_sha, evidence_sha256;
owner_attests_same_logical_company, owner_attests_same_new_triplet_as_diagnostics,
all_known_callers_fenced, known_inflight_zero, integration_disconnected,
no_new_provider_call, no_activation, independent_fence_reviewed, all true.
UTC quiet time at least one hour, fence valid for the next three minutes and
at most 24 hours. An owner attestation is not a provider-issued certificate.

```
env -i PATH=/usr/bin:/bin LC_ALL=C unshare --net /usr/bin/python3 -I -B APPLY_SCRIPT --check REVIEW_SCRIPT OPERATOR REFRESH CONFIG CONFIG_SHA SOURCE_DIR LUKS_UUID_32HEX REVIEW_DIR REVIEW_SHA FENCE_FILE FENCE_SHA
```

Check mode validates files and exact existing OFF kit; no ledger startup, DB
touch, provider calls or publication. For **separate owner-approved actual
apply only**, switch to --apply. Trusted native foreground TTY displays both exact digests and complete held-only scope;
owner must type exactly 1 followed by Enter. Enter alone cancels; no default. Do not
paste keys, review SQL, proofs, or private timestamps in chat.

The host starts only the exact existing dedicated isolated ledger container,
runs rollback rehearsal, verifies fresh private input and fence again, then
publishes a durable root-only intent. Only the exact regenerated SQL may
change its final ROLLBACK and fixed success marker to COMMIT. The full
snapshot and prior four attempts are guarded inside transaction; two known
diagnostics are admitted deterministically with no replay, preserving older
cooldowns and held=true. A double read-only snapshot verifies six attempt
hashes, exact request identities, revised account, and all four buckets.
Only then the commit result is fsynced and candidate publication performed.
The candidate stays root-only. The new isolated collector directory is
root:10011 0750, credentials file 10011:10011 0400 and root-only receipt 0400.
An outer root-only staging directory protects bytes before atomic
RENAME_NOREPLACE. The credential payload is {"binding":...,"credentials":...}.
A future separately approved collector mounts this file read-only, not
volume-wide. No old credentials or UID permissions are altered.

Protected evidence: iiko-core-reconciled-authority-evidence/{intent.json,
commit-result.json,publication-result.json,index.json}. New credential
directory: iiko-wokker-core-reconciled-collector/{credentials.json,receipt.json}.
The final index is written only after verified clean shutdown of the exact
dedicated ledger. Proof and receipts retain same account/revision/HMACs,
four historical digests and two deterministic diagnostic intent/result pairs,
full after snapshot, actual cooldowns, no new accounts and held=true.

Crash handling: any durable intent or staging path inhibits automatic retry;
do not clear, reset, replay, replace or delete these paths. If process fails
after COMMIT but before readback, account is held and no candidate published.
If publication occurred before final index, account remains held, incomplete
index cannot authorize warmup, and no worker was started. Independently
review exact ledger/readback and root metadata before an explicit recovery
procedure. The script does not implement auto-recovery or hold clearance.
The old provider/consumer fence and same-company assertion must be checked
independently; neither AUTH 200 nor 18 unique organization IDs establishes
all reporting scopes. This PR must not be interpreted as runtime activation.

CI performs exact reviewed SQL in dedicated synthetic PostgreSQL 17.12,
then independent root-only temporary filesystem publication, no real provider
or secret.
