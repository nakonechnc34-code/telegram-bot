# Exact actual existing-account authority amendment — OFF default

Separate decision after #996 post400 protected archive, #997 existing
alternative app pair owner storage, and #997 exact private ROLLBACK review
SQL. This operator changes **only** the revision and credential fingerprint
of the existing account; no new account or quota, no methods or attempt
write, no cooldown reset, no business database, no provider or deployment.
It refuses any initial state other than the exact earlier 2 completed AUTH
rows, no TREE, same account/old fingerprint, immutable original hashes, no
active lease/hold, original four method buckets and exact snapshot.

The new pair remains in separate encrypted vault and reuses the same
company API key/binding. This operator reads only proof/receipt metadata,
never either credential bundle. It pins exact #997 review generator and
independently reviewed review-file SHA, reconstructs the exact rollback
SQL from archive/alternate receipt and selected revision, and refuses any
difference. Only after a distinct owner authority-change approval does it
construct exact same transaction with COMMIT; no generic SQL or blind
replacement. PG checks inside transaction exact snapshot, exclusive table
locks plus advisory batch fence, previous 2 rows and existing quota account;
only revision+credential_fingerprint updated. All cooldowns and timestamps
remain unchanged, no additional grant allowance.

## Closed host check

Use pinned exact sources: #994 operator, #996 diagnostic, #997 review
generator, this separate operator. Existing #994 source directory and
#984 refresh config unchanged. Existing protected #996 archive index SHA,
#997 alternate receipt SHA (root-only receipt, not secret file SHA), and
#997 private review SQL file SHA required.

```sh
python3 -I -B "$verified_amendment_operator" --check \
 "$verified_994_operator" "$refresh" "$cfg" "$cfgsha" "$sources" \
 "$verified_996_diagnostic" "$verified_997_review_generator" "$review_sql" "$review_sql_sha" \
 "$post400_index_sha" "$alternative_receipt_sha" "$luks_uuid"
```
Expect `AMENDMENT_EXACT_REVIEW_SAME_ACCOUNT_OFF_NO_PROVIDER_NO_DATABASE`.
No DB/provider from this check. Only after explicit separately agreed
authority amendment, owner native direct confirmation:
```sh
python3 -I -B "$verified_amendment_operator" --amend \
 "$verified_994_operator" "$refresh" "$cfg" "$cfgsha" "$sources" \
 "$verified_996_diagnostic" "$verified_997_review_generator" "$review_sql" "$review_sql_sha" \
 "$post400_index_sha" "$alternative_receipt_sha" "$luks_uuid"
```
Owner types AMEND SAME ACCOUNT ONLY (no credentials). Authority change
only, no provider scope consent. Dedicated ledger briefly started, exact
current private snapshot and components read-only verified twice. Root-only
LUKS2 **durable intent** published atomically before mutation. Intent
contains only exact prior/selected revision/fingerprint/receipt/SQL pins,
component hashes/owner consent. Interrupted state is HOLD and never replay,
even if intent exists but completion unknown. No new account or token.

After exact commit, independent read-only PG confirms same 2 prior hashes,
new distinct revision/fingerprint, same common account fields, method
hashes, attempt hashes, all timestamps/cooldowns and new full snapshot.
Root-only result and index on same encrypted mount
`iiko-alternative-authority-evidence`. Dedicated ledger stopped. Expect
`AMENDMENT_DURABLE_INTENT_PINNED_SAME_ACCOUNT_NO_PROVIDER`,
`AMENDMENT_DEDICATED_GATE_STOPPED_NO_PROVIDER`,
`AMENDMENT_SAME_ACCOUNT_COMMITTED_PRIOR_TWO_COOLDOWNS_UNCHANGED_OFF <index SHA>`.
Record only index SHA independently. On HOLD retain intent/ledger and
diagnose; never rerun or reset. This does not start alternate provider calls.
Future two-prior runner must bind exact resulting authority index and
unchanged company key; fresh separate consent and actual source/quota proof.
#994 one-prior runner cannot consume this state.

Synthetic target tests actual PG17 with exact same-account commit in
disposable fixture, old and new snapshot/attempt/component equality, no replay
and atomic intent metadata. No actual VPS/provider action in CI.
