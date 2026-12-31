# Alternate existing app, same shared company key — OFF

The two previously recorded AUTH attempts and #996 protected post400 evidence
remain immutable. The existing original #993 vault stays intact; no second
API key, no duplicate binding, no new account/allowance. This is a staged
legitimate alternative **existing** Server-to-Server app only if the owner
independently verified its identity in the developer portal and attested
prior successful use and appropriate Sales scope with the same company key.
Portal status is recorded as observed, not treated as proof of provider
acceptance. Module ID is for Front-Plugin, not Server-to-Server. Never
publish, rotate, activate, create a key, or launch Amvera as part of this.

User approval to retain a different app secret is distinct from approval to
change the existing account authority or later use the provider. No live
request from these scripts. The original common key and binding are loaded
only inside a trusted root no-network process, no stdout/argv/env/raw values
or snapshots, no swap/core; online privileged root risk remains. Only the
alternate app ID and alternate clientSecret are written to separate encrypted
UID10011 mode0400 file. No repeated original API-key or Sales secret input.

## Private portal receipt and one-time owner storage

Require #996 physical post400 archive marker/index SHA first. The exact
previous #993 source and expected LUKS2 UUID/mount must still be verified.
Record a root600 JSON receipt from actual owner-verified portal metadata,
without secret values; format:
```json
{
 "version": 1,
 "checked_at": "<actual UTC time>",
 "app_id": "<independently verified alternative existing app ID UUID>",
 "app_type": "server-to-server",
 "observed_status": "<actual UI status, not invented>",
 "portal_identity_verified": true,
 "owner_sales_scope_attested": true,
 "owner_same_company_key_attested": true,
 "owner_prior_app_working_attested": true,
 "post400_index_sha256": "<actual independently saved #996 archive index SHA>",
 "evidence_sha256": "<hash of actual private portal/owner observation>"
}
```
Only set owner attestation booleans from actual explicit approval, not a
claim that provider authorization has been proven. Record exact JSON SHA;
the portal review time must be within one hour (no provider authorization
from this historical receipt). Existing registered App ID must differ from
original stored one. No legacy secret or company key in receipt.

```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$verified_alternate_operator" --check \
 "$verified_993_script" "$encrypted_mount" "$luks_uuid" \
 "$post400_index_sha" "$portal_receipt" "$portal_receipt_sha"
```
Expected `ALTERNATIVE_DISTINCT_APP_SAME_COMPANY_ARCHIVE_OFF_NO_PROVIDER_NO_DATABASE`.
Then, only after separate explicit owner approval to persist the alternate
pair and reuse already stored company key:
```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$verified_alternate_operator" --provision \
 "$verified_993_script" "$encrypted_mount" "$luks_uuid" \
 "$post400_index_sha" "$portal_receipt" "$portal_receipt_sha"
```
Owner direct native TTY, no observation/logs/screenshots, types
SAVE ALTERNATIVE APP SECRET; next one hidden input only the *existing
alternative app* clientSecret from an independent saved original.
No old app secret or API key. Never reset a lost secret in this operator;
if unavailable, HOLD rather than retype remembered wrong data. Original
company HMAC and binding verified against immutable archive; new app
credential fingerprint computed using exact same API key in memory. Atomic
root-only staging, separate root:10011 mode0750 directory
`iiko-alternative-app-vault`; only alternate-app.json UID10011 0400 and
receipt.json root0600. No overwrite; original bundle and #996 archive unaltered.
Expected `ALTERNATIVE_OWNER_PAIR_ATOMIC_SAME_COMPANY_OFF_NO_GRANT_NO_PROVIDER`.
There is **still no active authority change**, request or provider acceptance.

## Same account authority amendment — review / ROLLBACK ONLY

Current grant contains exact old Sales credential fingerprint. Never use
new app pair under it or create a fresh account to avoid cooldown. A future
separately approved amendment must change only revision and credential
fingerprint of the **same account**, preserve both old AUTH attempt rows,
four method buckets, account/limit settings, not_before timers, hold status,
observation and previous evidence exactly. No new grants, DDL, reset,
account duplication, historical rewrite, quota change or bypass.
Existing shared API key authorizes one admission ledger, not one per app.

This candidate generates an exact private **review-only SQL that always ends
ROLLBACK**, no DB connection/execution. Save root-only tmpfs file:
```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$verified_authority_review" --prepare \
 "$verified_993_script" "$encrypted_mount" "$luks_uuid" "$post400_index_sha" \
 "$alternate_storage_receipt_sha" "$new_review_sql_under_dev_shm"
```
Expected `ALTERNATIVE_SAME_ACCOUNT_REVIEW_SQL_ROLLBACK_ONLY <SQL SHA>`.
It binds exact prior/current ledger snapshot and both immutable attempt
hashes, same company-HMAC proof receipt, database OID and old/new revision,
dedicated DB role/socket, session advisory fence, explicit table locks,
no active lease/hold. Enforces no change to any other field or method/
attempt row and rolls back. Separate reviewed explicit actual authority
amendment operator/approval required; do not strip the rollback from this
artifact or run production. Only synthetic CI commits the candidate within
a disposable fixture to prove exact parity; no actual host access here.

Later collector must read only both original and alternate pair RO files
inside dedicated UID10011, derive alternate credential exactly using
existing company API key and binding/HMAC, verify new independent authority,
old two attempts and cooldown, fresh owner approval and official docs.
No new provider request until specific authorized correction, actual
alternative app scope and remaining-capacity risk reverified. A new
scoped diagnostic runner for two immutable prior attempts is separate;
#994 one-prior continuation refuses this state. Do not retry the same
failed credential, invent provider response/body, or reset the ledger.
