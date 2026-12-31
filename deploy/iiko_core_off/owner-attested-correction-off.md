# OFF owner-attested correction of demonstrably mistyped company key

Distinct contract, NOT the independent-provider receipt path (#1013).
RFC9110 §15.5.2 final 401 means request not applied. The actual synchronous
iiko AUTH denied, no token returned/no TREE and receiver closed; exact local
read-only #1013 proves expired held reservation linked to immutable third AUTH.
Native challenge proved old stored API key mismatch; sealed #1012 candidate
contains authoritative current pair. The owner attests current company key
unblocked/license active and previously observed future integration validity.
Independent provider license/unblock verification and support response are
explicitly FALSE, never fabricated. Any explicit observed provider block
fails closed. No grant reset. No live provider request authorized here.

Prepare private root600 truthful attestation JSON (independent reviewed SHA
pins, no raw secret):
```json
{"version":1,"action":"owner_attested_corrected_key_requalification_review","checked_at":"<actual UTC owner attestation>","qualification_sha256":"<local #1013 receipt>","candidate_receipt_sha256":"<actual #1012 candidate receipt>","request_index_sha256":"<prior #1000 request evidence index>","official_protocol_final_denial_verified":true,"official_protocol_evidence_sha256":"<reviewed RFC/iiko docs and actual denied exchange>","owner_attested_current_key_unblocked_license_active":true,"owner_attested_existing_company_key":true,"owner_attestation_evidence_sha256":"<actual owner statement>","prior_portal_key_active_until":"<actual ISO validity date>","prior_portal_observation_evidence_sha256":"<actual official portal observation>","independent_provider_license_unblock_verified":false,"official_provider_support_response_obtained":false,"no_explicit_provider_block_observed":true,"correction_only_no_new_account_no_provider":true}
```
External review pins must originate from actual evidence. Portal validity
not an independently confirmed Cloud API license or unblock. Request and
candidate pins exact independently observed. No provider bypass.

```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$correction" --review \
 "$verified_1013" "$verified_993" "$vault" "$luks" "$local_proof" "$local_proof_sha" \
 "$candidate_receipt_sha" "$attestation_file" "$attestation_sha" /dev/shm/wokker-corrected-review-one
```
Root isolated memory only HMAC verification of original binding and candidate;
encrypted LUKS2 guard. No DB connection. Review SQL ends unconditional ROLLBACK.
Manifest SHA externally pin; no arbitrary SQL. Reconstructs exact #1013
review, not fabricated provider evidence. Read-only qualification <=1 hour,
owner attestation <=2 hours. If stale, actual fresh qualification/attestation.

```sh
unshare --net -- env -i PATH=/usr/bin:/bin LC_ALL=C python3 -I -B "$correction" --check \
 "$verified_994_operator" "$refresh" "$cfg" "$cfgsha" "$sources" "$luks" "$review_dir" "$review_manifest_sha"
```
Check exact files, images, ledger stopped, no provider/database. ONLY after
separate informed user approval for this specific same-account correction,
change --check to --apply. Native owner confirms 1, no credential input.
Rechecks all pins, exact live three-row held/reserved snapshot, expired lease,
all old cooldowns, writes durable intent on existing encrypted volume before
the exact recomputed commit. Only existing account revision+credential
fingerprint and specific held/reserved owner/request/lease fields change.
All 3 attempts retain exact digest/state (third uncertain), four method
timestamps and every other account attribute unchanged. No insert/reset/delete.
Stops ledger, no provider call. Outputs amendment index SHA. On HOLD retain
intent/evidence, do not repeat or reset. Corrected vault candidate remains
distinct from old credentials. Separate fresh user authorization and
auth-only contract needed for single corrected-credential AUTH; no TREE or automation.
