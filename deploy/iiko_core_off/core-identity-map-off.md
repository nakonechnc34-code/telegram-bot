# CORE two-call active directory identity qualification · OFF

Actual one-shot host candidate, after exact #1035 same-account held index.
One AUTH and one inventory organization TREE for all independently confirmed
eligible active nonoffice local restaurant cards. No per-point calls, OLAP,
notification, public routes, token persisted, scheduler or production publish.

Official iiko developer docs:
- https://api.iiko.help/docs/en/guides/restaurant-chains/ : a single empty
  inventory TREE POST returns chain hierarchy; no need per-point API reads.
- https://api.iiko.help/docs/en/guides/olap-reports/ : dynamic report field
  metadata must establish canFilter/canGroup, examples use Organization.Id.
  Existing #920 Sales implementation explicitly uses Department.Id only when
  live metadata permits and the echoed exact Department UUID matches. A TREE
  DEPARTMENT iikoUid is **not** a Cloud /api/1/organizations organizationId.
  This receipt never certifies organization linkage or report authorization.
  Raw OpenAPI JSON endpoint was not accessible through web lookup; the official
  human-readable guide plus exact existing adapter are the bounded sources.

## 1. Local directory input, no provider

Read-only exact protected restored PG17.12 Unix identity (not app writes):
```
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -I -B DIRECTORY_EXPORT --export LOCAL_IDENTITY_EVIDENCE_HELPER /mnt/wokker-db-secure 55432 DATABASE_OID SYSTEM_ID /dev/shm/wokker-core-local-directory-20270101.json
```
Use actual independently verified OID/system and the exact #984 local helper.
Output only active/eligible/unmapped counts and SHA. Root0400 output in tmpfs.
The old #984 active status exclusion semantics and binary #1002 exact key
profile, original name/code lengths, exact mapping digest and unique
restaurant_integrations pairs are used. Office/closed excluded. Missing or
ambiguous link is counted, never guessed. Authorized scope is only eligible
cards; actual active count may not equal 18 organizations count.
No actual local data accessed in development. CI exercises exact SQL on
disposable protected-shape PG17.12 with 18 eligible, 1 active missing link,
office and closed fixture excluded.

## 2. Scope receipt (do not fabricate)

Root-owned mode0400/0600 JSON under /dev/shm pinned separately:
version=1, action=CORE_INDEPENDENT_ALL_ELIGIBLE_IDENTITY_TWO_READ_SCOPE_REVIEW,
checked_at (within 5m), expires_at (within 10m, enough for all one-shot steps),
account/revision from actual #1035 applied receipt, directory_evidence_sha256
(exact export, ≤30m), active_count, eligible_count,
provider_policy_sha256 (independent reviewed official policy),
old_callers_evidence_sha256 (recent actual old caller fence),
legacy_deploy_sha, quiet_since (>1 hour), fence_until,
provider_ca_path, provider_ca_sha256, provider_ipv4 (packaged CA and official
DNS; no HTTP), exact_paths=[/api/v2/access_token,/api/inventory/v2/organizations/tree],
quota_policy_reviewed, remaining_capacity_unknown, independent_directory_verified,
company_authorized, all_known_callers_fenced, known_inflight_zero,
integration_disconnected all true.

Those flags require external reviewer evidence; a positive 18 count cannot
establish reporting license, department mapping, organization linkage, or
an independently refreshed remote dashboard. Historical remote stop + current owner
attestation + current local empty container inventory are explicitly distinct.
Unknown external callers cannot be ruled out; native confirmation specifically accepts
this residual risk for two reads only. No auto scope from guessed IDs.

## 3. Host operator

Root-owned separately pinned host; code dir root0755/0555 exactly
core_revenue_release.py, core_identity_map_contract.py, core_identity_map_worker.py,
revenue_warmup_fixture.py. Existing exact #1035/#1015 operator and refresh,
#1032 review helper and #980 private TLS bridge reused.
```
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -I -B IDENTITY_HOST --check REVIEW OPERATOR REFRESH CONFIG CONFIG_SHA SOURCE_DIR LUKS_UUID_32HEX APPLIED_INDEX_SHA SCOPE_FILE SCOPE_SHA DIRECTORY_FILE DIRECTORY_SHA CODE_DIR
```
Preflight local receipt/directory/credential HMAC/installed image only; no
ledger startup, database or provider requests. For separately approved actual
one-shot replace --check by --execute. Native foreground TTY shows count and
scope/index/directory hashes: type exactly 1 + Enter (nothing else). Root
durable no-replace intent, release rollback rehearsal, exact commit changes
only held=false, preserves all six attempts/limits/cooldowns. Existing dedicated
Unix gate and UID10011 network-none collector with read-only mounted credential
bundle, host TLS relay maximum two streams to official certificate/DNS-pinned
host. No direct provider socket and one permit before each request.

Exactly one returned TREE traversed ≤10,000 nodes, exact case-sensitive
DEPARTMENT name/code and globally unique valid iikoUid. No casefold alias,
duplicate pair/UUID/missing card yields HOLD for only that card (malformed
tree holds entire batch). Store matched Department GUID only; no raw provider
body, no organizationId, no token. No next consumer authority. Rehold same
account and stop exact isolated ledger preserving all eight attempts and 600s
auth/dictionary cooldown. If process fails, durable intent remains no-retry,
re-hold preserves uncertain reservation; if rehold cannot be proven, stop
ledger and no success index. Never clear or reset.

Protected root-only output under iiko-core-identity-map-evidence:
intent.json, release-result.json, complete-result.json, reheld-result.json,
index.json, hash-versioned candidate. No current pointer. Success index
CORE_PRIVATE_IDENTITY_MAP_STAGED_HELD_OFF includes all file hashes, same
reconciliation and directory/scope/manifest pins, actual counts, held=true,
ledger_stopped=true, provider_calls=2, all publication/organization/report
authority false. Candidate format CORE_IDENTITY_MAP_PRIVATE_V1_NOT_REPORT_AUTHORITY
with exact card/digest/department or HOLD state; can be reviewed and pinned
for a future Department.Id-specific Sales proof only.
**Subsequent four-call revenue must use a NEW continuation operator with
eight exact old hashes, reheld snapshot and 600s preserved bucket cooldown.
Do not run existing six-prior #1037 warmup against this ledger or reset it.**

CI: closed PG17.12 exact release rollback/commit, two local TLS reads and
rehold, local SQL exporter fixture, 18 mappings from single synthetic TREE,
ambiguity, malformed response, scope proof/TTY negatives. No real VPS,
credentials/provider/app data; actual root host orchestration still awaits
preflight. No main merge/deployment.

## Scope materializer (recommended instead of typing giant JSON)

Root-only mode0400/0600 small owner record under /dev/shm:
version=1, action=CORE_OWNER_CURRENT_TWO_READ_IDENTITY_FENCE_REVIEW,
owner_attested_at (actual owner statement UTC, ≤1h),
reviewed_at (review UTC ≤5m), fence_until (owner confirmed UTC),
source_evidence_sha256 (reviewed owner message evidence),
owner_attests_same_logical_company=true, owner_attests_same_new_triplet_as_diagnostics=true,
owner_attests_current_known_callers_off=true, owner_attests_known_inflight_zero=true,
fresh_remote_dashboard_verified=false.

Separate root-only reviewed official policy record under /dev/shm:
version=1, action=CORE_OFFICIAL_TWO_READ_IDENTITY_POLICY_REVIEW,
checked_at (≤30m), official_urls=[https://api.iiko.help/docs/en/guides/restaurant-chains/,
https://api.iiko.help/docs/en/concepts/api-overview/,
https://api.iiko.help/docs/en/concepts/rate-limits/],
exact_paths (same AUTH,TREE, exact order), source_evidence_sha256 (reviewed official
policy evidence), read_only_identity_only=true, quota_policy_reviewed=true,
remaining_capacity_unknown=true, fresh_provider_portal_verified=false,
provider_license_independently_verified=false.

Official rate guide describes API-key shared group limits, no retry of validation
errors, and Retry-After handling for 429; current remaining capacity remains unknown.
The actual conservative gate stays 2/600/60/1000; no provider override.

```
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -I -B SCOPE_MATERIALIZER --prepare REVIEW OPERATOR REFRESH CONFIG CONFIG_SHA SOURCE_DIR LUKS_UUID_32HEX APPLIED_INDEX_SHA DIRECTORY_FILE DIRECTORY_SHA OWNER_FILE OWNER_SHA POLICY_FILE POLICY_SHA LOCAL_IDENTITY_EVIDENCE_HELPER CODE_DIR SCOPE_OUTPUT
```

Verifies exact #1035 historical applied/fence evidence, root directory and
owner/policy SHA pins, current local no containers and existing images, exact
packaged CA and official DNS (not HTTP). Creates scope output root0400 and
two root-only sibling evidence files (.fence-evidence.json, .ca-dns-evidence.json).
Fixed stdout status and scope SHA only. No credential file read, database,
provider request or release. This is not a native approval: the subsequent
actual operator still requires action-time digit 1 after disclosing the
historical/current evidence differences and residual risk.

For an operator who has independently reviewed the existing owner statement
and official policy artifact, a short metadata-only subcommand creates the
two exact receipt files without typing JSON:
```
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -I -B SCOPE_MATERIALIZER --receipts OWNER_EVIDENCE_SHA ACTUAL_OWNER_ATTESTED_UTC OWNER_FENCE_UNTIL_UTC OFFICIAL_POLICY_EVIDENCE_SHA OWNER_OUTPUT POLICY_OUTPUT
```
Both source hashes must identify retained reviewed evidence, not invented
values. Fixed status and two file hashes only; no provider authority,
remote-dashboard or license claim, and no replacement of the actual native
one-shot approval.
