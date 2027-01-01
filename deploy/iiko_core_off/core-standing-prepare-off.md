# Standing host current scope preparation OFF

One exact root-only helper combines existing fresh directory read-only export, #1053 owner/policy receipts, scope and #1073 host --check. It cannot release, execute provider or mutate DB. DNS and packaged CA verification only. The operator must supply actual reviewed prior index digests, independently retained owner/policy evidence digests, actual fresh owner UTC/reference and confirmed fence expiration. Remote dashboard placeholders are "-" "-" if not actually fresh. Owner reference only, no keys. It accepts known current 14 active eligible cards, no office/closed, exact 16 prior evidence, no other Docker containers. Never fabricate owner/fence or provider scope.

```
python3 -I -B "$ac/prepare.py" --prepare "$ng/scope.py" "$rr2" "$PWD/vault_continuation_operator.py" "$PWD/refresh_identity_operator.py" "$de" "$osc" "$ac" /root/identity-refresh.json "$cpin" /root/wokker-cont-src "$lk" "$ix3" "$ix4" "$OWNER_EVIDENCE_SHA" "$ACTUAL_OWNER_UTC" "$OWNER_EXPIRY_UTC" "$OWNER_REFERENCE" "$POLICY_EVIDENCE_SHA" - -
```

Source config path is the already protected root config; its actual hash and LUKS UUID are caller supplied, not hardcoded. Helper reads the configured exact local helper and app PG target, never key content itself. All subprocess stdout allowlisted; fixed categorized HOLD marker only, no raw output. All new receipts /dev/shm root0400; unique names, no overwrites. Successful output: `CORE_STANDING_SCOPE_AND_HOST_CHECK_READY_OFF_NO_PROVIDER LAUNCH_REVIEW_FILE LAUNCH_REVIEW_SHA`. Scope expires quickly (8 min, freshness <=5min); run only when ready for the subsequent standing service. If portal is later to coexist, initial helper check must run with Docker empty, then separately create exact independently verified portal and pin #1073 coexistence; rerun host check with appended coexist proof before launching. The saved output argv is for **empty-Docker mode only** and must not be used if any portal is present. 

The helper's `--argv FILE SHA` emits verified NUL-delimited exact execution argv but NEVER executes it. It rejects stale scope, changed sources/receipts and incomplete proof. After actual standing authorization, only the root operator may use the saved argv as already reviewed, and must first check all arguments and empty Docker:
```
mapfile -d '' -t args < <(python3 -I -B "$ac/prepare.py" --argv "$LAUNCH_REVIEW_FILE" "$LAUNCH_REVIEW_SHA")
test "${#args[@]}" -eq 18
# Operator's separate explicit decision; one-shot service, no auto restart.
# systemd-run --unit=wokker-core-standing --property=Restart=no --property=TimeoutStopSec=90s "${args[@]}"
```
No release or provider call in CI; tests mock the wrapper subprocess boundary and verify exact pinned source and ordering, not real host orchestration.
