# New CORE same-account reconciliation — OFF and review-only

Parent #1028 created exactly two diagnostics outside the old dedicated gate.
Running this script **does not call iiko, does not connect to a DB, start
Docker, write a credential file, alter grants or activate a collector**.
It validates root-only LUKS2 files locally and emits one root-only tmpfs
review bundle. Use the actual #1027 candidate receipt and #1015 prior index
pins from the owner's trusted receipt, not copied from an unverified source.

```
python3 -I -B core_authority_reconciliation_review.py --review VAULT_HELPER PROTECTED_ROOT LUKS_UUID PRIOR_INDEX_SHA CANDIDATE_RECEIPT_SHA /dev/shm/wokker-core-reconcile-UNIQUE
```

Must run in an isolated network namespace with no swap and the exact pinned
vault helper. **Do not send the resulting SQL/proof to chat or logs**. Only the
generic marker and private proof hash may be reported; no raw credential,
binding, token, restaurant IDs, provider response body or fingerprint is
printed. Retain the original protected evidence directories unchanged.

The old gate remains held; the review uses the #1015 exact fourth attempt,
reservation digest, four original rows, current revision, DB OID and full
snapshot. A different live row, newer ledger mutation, indefinite hold, or
an unexpired reservation is not treated as permission to proceed. It appends
two deterministic completed request/owner identities with the intent/result
hashes in private proof and extends (never resets) account/auth/dictionary
cooldowns. Dictionary is the exact bucket for organizations in the pinned
GateCore. The old attempt rows remain byte-for-byte unchanged. The resulting
account still has held=true and no runtime credential grant. The SQL ends
with unconditional ROLLBACK and no host execution path exists.

The new credential HMAC and company-key HMAC are computed against the
unchanged original binding. Only credential fingerprint and revision are
rehearsed in the dedicated single-credential ledger; company-key HMAC is in
the private proof. Do not populate company-mode/roster fields: they represent
a separate qualification and must stay false/null. The historical 401
attempts are not relabeled successful. The two diagnostics establish only
AUTH HTTP 200 and count 18 unique IDs, not complete reporting scopes, current
license independently verified, stable organization identities, or no
other external consumers. #1028 pins candidate receipt but does not embed
a keyed credential digest in its evidence, so root-only custody and owner
attestation of the same candidate must remain explicit.

Next separate approval: independently verify the exact review bundle and
fresh ledger with a closed host gate, explicit owner same-company attestation,
old consumer fence, current scope and capacity. A reviewed transactional
apply must retain the four old attempts, add both evidence identities once,
and keep runtime OFF. After durable readback and separate privilege review,
publish a new directory atomically without replacing old storage, root:UID
10011 dir 0750, UID 10011 credential payload mode 0400, root-only receipt,
and mount that single file read-only only into a separately approved
collector with the new revision. Do not chmod the root-only candidate,
reuse an old collector mount, print secrets, grant new credentials to other
roles or enable startup automations. This PR does not implement host apply,
credential publication, hold clearance, provider warmup or scheduling.

CI uses disposable network-none PG17.12 exact-head fixture; tests compare
the rollback against full ledger snapshot and use a test-only COMMIT to
prove immutable history, monotonic cooldowns and failure on replay. No real
VPS, real DB, real credentials or provider is involved.
