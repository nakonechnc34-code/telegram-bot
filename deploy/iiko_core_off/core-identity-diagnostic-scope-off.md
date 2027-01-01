# CORE diagnostic scope materializer OFF

Requires independently pinned completed #1040 identity-only map, original
#1035 reconciliation/historical fence, exact old #1015 local-card proof and
a fresh independently exported current directory. No name guessed: select the
old authorized local key/name/code+digest from exact private archive and require
the current whole eligible directory to match all prior identity cards and counts.
If that card is no longer active/eligible or changed, HOLD. No raw identifiers
printed; the selected card is disclosed only by the subsequent native host
approval prompt. Zero strict UUID matches yields department=null,
independent_department_verified=false; no report scope implied.

Official documentation reviewed: [OLAP reports](https://api.iiko.help/docs/en/guides/olap-reports/),
[Analytics and reports](https://api.iiko.help/docs/en/guides/analytics-and-reports/),
[Restaurant chains](https://api.iiko.help/docs/en/guides/restaurant-chains/),
[API overview](https://api.iiko.help/docs/en/concepts/api-overview/), and
[Rate limits](https://api.iiko.help/docs/en/concepts/rate-limits/). Exact
four request paths, up to 1 OLAP only; live license/current remaining quota
not independently verified. No provider HTTP, token, DB, credential read,
activation or deployment. Local Docker read metadata/zero containers and
bundled CA/public DNS only. Separate worker host requires native consent.

Code location is a separate root-protected nonwritable directory with exact
four public source files checked by the materializer:
core_identity_diagnostic_release.py, core_revenue_release.py,
core_identity_map_contract.py, core_scope_evidence_check.py.
The existing exact CA/DNS helper, config/review/operator/refresh source pins
remain as in #1040.

After user authorization and independent evidence review only, root-local
`--receipts` constructs two short-lived private /dev/shm files:
```
sudo python3 -I -B "$SCRIPT" --receipts \
 "$OWNER_EVIDENCE_SHA" "$OWNER_ATTESTED_UTC" "$FENCE_UNTIL_UTC" "$POLICY_EVIDENCE_SHA" \
 "$FRESH_REMOTE_EVIDENCE_SHA" "$REMOTE_CHECKED_UTC" "$NEW_OWNER" "$NEW_POLICY"
```
Use both "-" placeholders for remote unverified; never invent a current
check. Independently verified remote dashboard evidence is fresh max 15min
through scope expiry. Unknown external callers cannot be ruled out even
when known remote apps are stopped; native consent must disclose and explicitly
accept residual risk only for the subsequent diagnostic.
Then root-local materialization (no provider call, database or start):
```
sudo python3 -I -B "$SCRIPT" --prepare \
 "$REVIEW" "$OPERATOR" "$REFRESH" "$CONFIG" "$CONFIG_SHA" "$SOURCES" "$LUKS" \
 "$IDENTITY_INDEX_SHA" "$CURRENT_DIRECTORY_FILE" "$CURRENT_DIRECTORY_SHA" \
 "$NEW_OWNER" "$OWNER_RECEIPT_SHA" "$NEW_POLICY" "$POLICY_RECEIPT_SHA" \
 "$CA_DNS_HELPER" "$CODE_DIR" "$NEW_SCOPE_FILE"
```
Scope output exact helper #1043 contract, 0400 and exclusive; companion
fence and CA/DNS evidence files root-only. Stdout fixed marker and hash only.
Successful materializer does not authorize or execute requests. No main/Amvera.
Synthetic tests verify null UUID, exact current roster selection, actual remote
evidence pin/freshness, untouched unknown risk, 4 paths/1 OLAP and negatives.
