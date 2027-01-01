# CORE bounded diagnostic + old exact Sales fallback · OFF

After actual #1040 identity-only map 14 eligible, 0 strict Department GUID
matches, the prior retained candidate has no raw TREE and only HOLD states.
It cannot distinguish missing UUID from exact name/code mismatch, and cannot
be used as a report authority. This continuation reuses exact prior-eight
ledger receipt (#1043), only after all persisted 600s bucket cooldowns elapsed.
Separate owner action is mandatory; no repeat of prior intent or resetting
quota. No actual provider/VPS access in development.

Old #920 iiko_sales.fetch_card_sales_range is the actual report adapter. It
derives exact DEPARTMENT name/code pair from TREE. Nonzero iikoUid is optional
for old exact identity matching; Department.Id is preferred only if current
metadata allows filter/group. Old text fallback uses exact Department/
Organization name and exact code field (historical fetch_card_reference used
Organization and Organization.Code). This continuation reuses that parser,
independently derives/checks exact outgoing scope payload, and prefers
**both name and code** report columns for text fallback. If and only if zero
usable code columns exist, old unique-name-only fallback remains available
when fresh TREE already proved an exact name+code pair and globally unique
casefold name; exact name filter/group and echoed name, no ambiguous code.
Any available echoed Department.Id must equal the fresh known UUID. No fuzzy alias, coercion,
organizationId→iikoUid inference, or cross-namespace UUID assumption.

Official guides: https://api.iiko.help/docs/en/guides/restaurant-chains/
(single TREE hierarchy); https://api.iiko.help/docs/en/guides/olap-reports/
(dynamic fields/metadata capability); https://api.iiko.help/docs/en/concepts/rate-limits/
(shared API key/group quotas, no repeated validation errors). Current remaining
capacity not independently known.

## Actual approved next step, not executed here

Exact #1043 helper and pinned actual #1040 result/reheld snapshot; native
digit 1 approves **up to four** reads for one independently chosen exact local
card: AUTH, TREE, columns, one OLAP only on exact current local pair and
authorized metadata/echo. TREE diagnostic all eligible cards from one
response; no per-restaurants calls. If selected exact pair absent/ambiguous,
stop after TREE and preserve reason (2). If metadata fails exact scope,
stop before OLAP (3). If report response does not echo exact scope, partial
days or other parsing rejection, preserve diagnostics only (4). A provider
401/429/unknown is HOLD/no retry, not successful prefix. Success is private
normalized revenue for two Moscow dates, unknown checks/discounts remain
null; no publication or current pointer.

Exact code dir root0755/0555 contains core_identity_diagnostic_release.py,
core_identity_diagnostic_worker.py, core_identity_map_diagnostics.py,
core_revenue_release.py, revenue_warmup_fixture.py. Existing pinned #980
provider TLS bridge and #1041 operator configuration. Scope file from separate
reviewed #1043 diagnostic scope materializer (nullable prior dept for HOLD
card); remote independent current evidence if available; unknown external
callers residual remains explicit. CLI:
```
env -i PATH=/usr/bin:/bin LC_ALL=C /usr/bin/python3 -I -B HOST --check REVIEW OPERATOR REFRESH CONFIG CONFIG_SHA SOURCE_DIR LUKS_UUID IDENTITY_INDEX_SHA SCOPE_FILE SCOPE_SHA CODE_DIR
```
No database/provider in check. Separately approved --execute requires native
exact digit. Durable root-only no-replace intent, release rollback/commit,
isolated UID10011 network-none collector, exact raw TLS relay maximum four
streams; physical completed-stream count equals durable new prefix, unused
relay closed after diagnostic prefix. Always rehold exact account and stop
ledger, preserve all previous eight + actually completed/uncertain rows and
cooldown; never reset or retry. No successful index if rehold unverified.

New root-only private evidence under iiko-core-diagnostic-fallback-evidence,
candidate CORE_DIAGNOSTIC_FALLBACK_PRIVATE_V1_NOT_PUBLISHABLE, sanitized
aggregate TREE schema and exact-pair diagnostics + private per-card local
identity/status, known exact matched Department GUID only, no raw TREE,
provider orgId or token retained. Exact metadata field names/capabilities
are private; no raw business values except qualified selected point revenue
in protected private candidate. Index records actual completed prefix,
reheld snapshot, result/complete/release/intent hashes and no publication.

Safe aggregate-only protected receipt reader (no DB/provider or names/IDs):
```
python3 -I -B SUMMARY --identity REVIEW HELPER /mnt/wokker-db-secure IDENTITY_INDEX_SHA OLD_1015_INDEX_SHA
python3 -I -B SUMMARY --diagnostic REVIEW HELPER /mnt/wokker-db-secure DIAGNOSTIC_INDEX_SHA
```
First confirms prior card/hashes and that historical 0 UUID match has no
recoverable reason. Second emits fixed counters including dept nodes,
iikoUid/organizationId/id presence, exact name/code/pair and duplicates,
selected state and metadata capability booleans. No raw identifiers.

Tests on disposable isolated native PostgreSQL17.12/local verified TLS:
actual old adapter exact no-UID name/code fallback, selected mismatch 2
reads, metadata missing code + duplicate name 3 reads, exact unique name-only fallback 4 reads, bad echoed code 4 reads no result,
schema counters and exact rehold. No live host/provider or merge/deploy.
