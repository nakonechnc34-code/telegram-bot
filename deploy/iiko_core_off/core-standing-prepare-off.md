# Standing host current scope preparation OFF

One exact root-only helper combines existing fresh directory read-only export, #1053 owner/policy receipts, scope and #1073 host --check. It cannot release, execute provider or mutate DB. DNS and packaged CA verification only. The operator must supply actual reviewed prior index digests, independently retained owner/policy evidence digests, actual owner attested UTC/reference (within 60 minutes), fresh independent review at execution, and confirmed fence expiration. Remote dashboard placeholders are "-" "-" if not actually fresh. Owner reference only, no keys. It accepts known current 14 active eligible cards, no office/closed, exact 16 prior evidence, no other Docker containers. Never fabricate owner/fence or provider scope.

```
python3 -I -B "$ac/prepare.py" --prepare "$ng/scope.py" "$rr2" "$PWD/vault_continuation_operator.py" "$PWD/refresh_identity_operator.py" "$de" "$osc" "$ac" /root/identity-refresh.json "$cpin" /root/wokker-cont-src "$lk" "$ix3" "$ix4" "$OWNER_EVIDENCE_SHA" "$ACTUAL_OWNER_UTC" "$OWNER_EXPIRY_UTC" "$OWNER_REFERENCE" "$POLICY_EVIDENCE_SHA" - -
```

Owner evidence source digest must cover retained actual owner reply (message reference, verbatim response, received UTC) and exact question (reference and verbatim text if response is a simple yes), plus actual review UTC. Do not invent a fresh attestation from historic fence or generic priority instruction. The policy evidence source digest is a retained real official-documentation review: actual review UTC, four exact URLs from #1053, facts about shared API-key group windows and unpublished caps, 429 wait, validation failures do not retry, exact scoped OLAP capabilities, explicit remaining capacity/license uncertainty, and unchanged local 600s gate. Previous scope provider_policy_sha256 is an outer receipt digest; compare it to exact old receipt, then compare its source_evidence_sha256 to retained source review. It is not interchangeable with source digest. No raw owner text, keys, or license data in launch receipt.

To diagnose only source metadata/pins, replace `--prepare` with `--pins` and reuse exact arguments. No directory read, no files written, no DB/DNS/provider call; output `CORE_STANDING_PINS_OK_NO_DATABASE_NO_PROVIDER` or fixed pin label/reason only. The original owner UTC always stays in #1053 owner receipt, and expiry may not exceed original attestation +2h; the separate standing review checked_at is freshly captured after exact scope qualification. No extension of owner approval.

Source config path is the already protected root config; its actual hash and LUKS UUID are caller supplied, not hardcoded. Helper reads the configured exact local helper and app PG target, never key content itself. All subprocess stdout allowlisted; fixed categorized HOLD marker only, no raw output. All new receipts /dev/shm root0400; unique names, no overwrites. Successful output: `CORE_STANDING_SCOPE_AND_HOST_CHECK_READY_OFF_NO_PROVIDER LAUNCH_REVIEW_FILE LAUNCH_REVIEW_SHA`. Scope expires quickly (8 min, freshness <=5min); run only when ready for the subsequent standing service. If portal is later to coexist, initial helper check must run with Docker empty, then separately create exact independently verified portal and pin #1073 coexistence; rerun host check with appended coexist proof before launching. The initial saved argv is for **empty-Docker mode only**. After exact #1087 public portal coexist proof is materialized, use one additional check that neither opens a provider nor repeats the directory export:
```
python3 -I -B "$ac/prepare.py" --coexist-check "$LAUNCH_REVIEW_FILE" "$LAUNCH_REVIEW_SHA" "$PORTAL_PROOF_FILE" "$PORTAL_PROOF_SHA"
```
Output `CORE_STANDING_COEXIST_HOST_CHECK_READY_OFF_NO_PROVIDER NEW_LAUNCH_REVIEW_FILE NEW_LAUNCH_REVIEW_SHA`. Use only that new receipt for simultaneous portal+core; 20 arguments, not 18. 

The helper's `--argv FILE SHA` emits verified NUL-delimited exact execution argv but NEVER executes it. It rejects stale scope, changed sources/receipts and incomplete proof. After actual standing authorization, only the root operator may use the saved argv as already reviewed, and must first check all arguments and empty Docker:
```
mapfile -d '' -t args < <(python3 -I -B "$ac/prepare.py" --argv "$LAUNCH_REVIEW_FILE" "$LAUNCH_REVIEW_SHA")
test "${#args[@]}" -eq 18 # empty mode; exactly 20 for coexist receipt
# Operator's separate explicit decision; one-shot service, no auto restart.
# systemd-run --unit=wokker-core-standing --property=Restart=no --property=TimeoutStopSec=90s "${args[@]}"
```
No release or provider call in CI; tests mock the wrapper subprocess boundary and verify exact pinned source and ordering, not real host orchestration.
