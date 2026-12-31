# AUTH HTTP 400: stop, preserve evidence and compare unchanged fields OFF

The old stopped exact deployed Amvera commit and checked #920 adapter have
byte-identical `scripts/check_iiko_sales_access.py`. Same official Cloud
POST access-token URL, same three JSON string fields, method, encoding and
content type. Legacy reads the three environment variables with `.strip()`;
new vault values are already validated nonempty printable ASCII, no spaces.
Old direct session may keep alive or use configured HTTPS proxy, current
isolated relay uses urllib direct TLS and one connection per claim. Do not
change endpoint, API version, field name, headers or secret blindly. The
Cloud API is not the direct iikoRMS/backoffice API.

Official documentation:
- https://api.iiko.help/docs/concepts/authorization/
- https://api.iiko.help/docs/concepts/api-errors/
- https://api.iiko.help/docs/concepts/rate-limits/
- https://api.iiko.help/quickstart
- https://docs.amvera.ru/common_questions/env_export.html

HTTP400 means request/header/parameter validation; exact error body/code and
correlation ID were not retained, so exact failing field is unknown. HTTP400
must NOT be retried without a specific confirmed correction. Do not log raw
credentials, bodies or tokens. The owner states the Sales app Client Secret
was recently reset and old App ID/API key were unchanged. The old secret is
no longer a usable comparator. Do not rotate again or request old/new secret
for this comparison. Official docs describe old secret invalidation and
one-time visibility; no published activation delay was identified.

## Preserve two recorded attempts, no provider

Use the already verified exact #994 operator/host sources. Keep old #995
archive and old proof untouched. Locate fresh actual `wokker-cont-...` proof
and corresponding `-evidence` directory; stage contains failed single-use lock,
not a new identity result. Create one private root600 receipt **only from an
actual observed operator outcome** and actual UTC time:
```sh
umask 077
cp=$(sha256sum "$newproof/continuation.json" | cut -d' ' -f1)
phasefile=$(mktemp /dev/shm/wokker-auth400-phase-XXXXXX)
printf '{"version":1,"operator_commit":"738b463d6aa94d9f88f01880b22b56e176be9a27","continuation_sha256":"%s","observed_at":"%s","phase":"AUTH_CLAIM_COMMITTED AUTH_HTTP_400","tree_claim_observed":false,"gate_stopped_observed":true,"no_retry":true}\n' "$cp" "$actual_observed_utc" >"$phasefile"
phasepin=$(sha256sum "$phasefile" | cut -d' ' -f1)
python3 -I -B "$verified_diagnostic" --diagnose "$verified_994_operator" \
 "$refresh" "$cfg" "$cfgsha" "$sources" "$original_prior" "$original_arm_sha" "$original_fp_sha" \
 "$newproof" "$new_evidence" "$phasefile" "$phasepin" "$luks_uuid"
```
Only dedicated PG17/Unix peer ledger is briefly started (no other container,
no provider bridge). Read-only exact SQL must prove two completed AUTH,
zero TREE, same existing grant, immutable original attempt hash, new distinct
attempt hash, no hold/active reservation/rate feedback, four method buckets.
Compute canonical current ledger SHA inside PG, repeat read-only equality,
retain original rows and cooldown unchanged, stop ledger. No business DB read.
Actual observed HTTP400 is a separate pinned fact from the durable state,
not inferred from a complete row. No SQL reset/new grant. Atomic root-only
LUKS2 archive `iiko-auth400-evidence` of new exact proof/receipt digests and
sanitized diagnostic excludes any binding, credentials, prior/new token,
relay order or grant SQL. Existing archive not replaced. Expect
`POST400_DEDICATED_GATE_STOPPED_NO_WRITE_NO_PROVIDER` then
`POST400_TWO_AUTH_PRIOR_IMMUTABLE_EVIDENCE_ARCHIVED_OFF <index SHA>`.
Retain only index SHA independently. On HOLD no re-run unless cause reviewed.

## Independent portal identity review (read only)

Check the *existing Sales app* active/approved, stable App ID, current
secret reset timestamp/status if shown, current application scopes and
configured IP allowlist (correct actual new server egress IP). Check iikoWeb
existing API key status/expiry and exact restaurant access. Do not change
application, allowlist, key or secret as part of diagnosis. Amvera masked
secret values cannot be independently exported from its stopped project
using documented interfaces; do not start old Amvera or try hidden APIs.

If owner has independently observed the current App ID or API key in
authorized developer portal/iikoWeb or a trusted original saved record,
compare only that field. Optional owner direct native hidden entry, no
client-secret input. If no independent record exists, skip comparison;
re-entering remembered same value proves nothing. Current vault HMAC match
does not by itself prove provider acceptance or old-field equality.

Use the same pinned installed collector image (verify exact ID as #994 host
checks), Docker network none, readonly rootfs, UID/GID10011, caps drop ALL,
no new privileges, 1 CPU/512MiB/64 PID/core0, logs none. **No ledger or business
database socket mounted.** Bind only verified public comparison script
readonly to `/verified/owner_compare_iiko_identity.py`, exact original
vault credential file readonly to `/vault/credentials.json`, exact prior
fingerprint file readonly to `/proof/fingerprint.json`. Use a native direct
owner TTY, sanitized environment:
```
/usr/bin/env -i PATH=/usr/local/bin:/usr/bin:/bin LC_ALL=C \
 python -I -B /verified/owner_compare_iiko_identity.py --app-id <original_fingerprint_sha>
```
Other options `--api-key`, `--both` only. No `--client-secret`. Type
COMPARE ONLY and independently sourced selected fields at hidden prompts.
Only fixed per-field MATCH/MISMATCH flags, no values, no write, no provider.
It verifies original vault/binding HMAC and fingerprint first, compares
normalized input with exact legacy `.strip()`, and exits. A mismatch needs
separate reviewed correction; a match does not prove provider acceptance.
No new AUTH without concrete correction and separate explicit scope.
