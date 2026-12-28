# WOKKER Schedule: network attendance mapping (off by default)

This draft widens the one-person pilot mechanically; it does not activate or
populate the network. A request can read only the **selected** active restaurant
the current supervisor is authorized to see. TU is territory-scoped. HR/РП and
WOKKER superadmin are network-scoped even if a workplace or ordinary job title
is recorded. Guests, standards and ordinary employees cannot use this route.
The server rechecks current grants, active employees and today's published plan
after the external read. No payroll, write, backfill, preload or network-wide scan.

## Verify the map privately, then configure it

1. iiko administrator: compare each active WOKKER restaurant's stable key to the
   authorized iikoCloud **organizationId** from developer-authorized organization
   metadata and the location in iikoChain. An OLAP building/department ID or a
   name match does not establish this pairing. Exclude closed and office rows.
2. HR confirms the WOKKER employee's stable ID and current restaurant assignment
   against iiko's employee UUID in that organization. An independently verified
   unique personnel number can support reconciliation; names alone cannot.
   This revision fails closed if a WOKKER or iiko employee is repeated across
   entries, since WOKKER's active restaurant assignment is single-valued.
3. For each organization confirm the stable IDs of attendance types that really
   represent presence, excluding break/absence. Preserve only those types in the
   map. Separately verify an actual current open record if possible before
   relying on the display; an empty valid response alone does not prove that
   this tenant synchronizes open iikoChain attendance.
4. Save the private mapping in exactly one of `WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP`
   (legacy JSON), `WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_B64` (standard,
   canonical Base64 of UTF-8 JSON, no line breaks), or
   `WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP_GZIP_B64` (canonical Base64 of one
   gzip stream containing the same UTF-8 JSON; a smaller alternative). The
   compressed form rejects trailing data and output exceeding 512 KiB. For Amvera use stage «Запуск»,
   mark the Base64 value **Это секрет**, and remove any other map key before saving
   the protected key. Base64 is transport encoding, not encryption. Generate the
   value privately from the verified JSON file; do not print it to the terminal
   or paste it into chat. Only use Amvera’s protected field. Empty or whitespace-only stubs are ignored for source selection only.
   Multiple nonempty values are rejected, except a Base64 and gzip+Base64 pair
   that both strictly decode to the same UTF-8 bytes with no nonempty raw value.
   Prefer one configured value. This exception never selects a divergent map.
   A malformed nonempty value is not trimmed and never triggers a fallback. Then put
   the dedicated application values in `WOKKER_IIKO_ROSTER_ATTENDANCE_APP_ID`,
   `WOKKER_IIKO_ROSTER_ATTENDANCE_CLIENT_SECRET`, `WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY`
   in protected server configuration. Reuse an organization API key only when
   iiko explicitly authorized that key for the dedicated app and these data.
   No implicit fallback to any Sales settings. Do not send secrets or staff
   IDs in chat and do not commit a real map. Keep
   `WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED` unset or `0` until approval.
5. The map has a maximum 90-day validity window. Track real mapping changes and
   refresh before it expires. For enablement, inspect approved scope and current
   org permissions separately; no flags are written by this PR.

Synthetic schema (all fields strict; numeric WOKKER user ID, string UUIDs):

```json
{
  "version": 1,
  "source": "iiko_cloud_attendance",
  "valid_from": "2026-12-20",
  "valid_until": "2026-12-31",
  "restaurants": [
    {
      "restaurant_key": "example",
      "organization_id": "00000000-0000-4000-8000-000000000001",
      "attendance_type_ids": ["00000000-0000-4000-8000-000000000002"],
      "employees": [
        {"wokker_user_id": 41, "iiko_employee_id": "00000000-0000-4000-8000-000000000003"}
      ]
    }
  ]
}
```

Bounds: 50 restaurants, 100 employees per restaurant, 8 work types per restaurant,
400 response rows per call. One selected point per cache key per five minutes,
one upstream attempt per application process per 30 seconds; no retry or scheduled
refresh. These are **per-process**, not cross-replica rate limits: keep a reviewed
single-process routing path or add shared sequencing before a distributed rollout.
The server filters unlinked or ineligible employees *before* requesting iiko and
again before showing results. An unavailable or stale response never indicates
nonattendance. A validated empty result is explicitly limited to matched employees.


## Read-only review of the configured map and saved attendance

Only the already authorized **actual superadmin** can use the optional mobile
schedule panel «Диагностика iiko → Проверить сохранённые явки». The explicit
`cache_coverage` request is limited and read-only; it does not refresh, replay
or contact iiko, change the selected map, or renew it. The displayed inclusive
Moscow-date window is taken from the server configuration after validating the
entire map structure (not the operator's previous exported file). A valid
structural window may already be expired. Its presence does not attest
credentials, iiko permissions, correct current assignments, or attendance.
With the network feature disabled or an invalid/unconfigured map it is not
reported. If cache coverage is unavailable but the configured window can be
validated, only that window is shown; the counts remain unmeasured.

For each gated point/date the diagnostics distinguish current/stale/no
snapshot, mapped/eligible and active home cards outside the base map, source
counts, projection count and known exact-generation projection remainder.
A missing point, invalid map, conflicting formats, outside-window or invalid
credential configuration has a finite reason (no values, person or source
identifiers exposed). An unknown reason is never treated as absence.

The cache report is not a new personnel reconciliation or direct source
verification. Use a fresh authorized narrow export and the existing
`scripts/wokker_iiko_map.py --report-only` for exact unmatched-card reasons,
and do not extend the map period just to clear the expiry warning.

## Renewal with a verified new export

The existing report is a cache-only observation, not an identity export. Do not
extend a previously verified map merely by editing its end date. Before the
inclusive expiry, obtain the three current authorized, narrowly scoped exports
from the same reviewed data sources; exclude inactive locations, but keep
independently verified unique personnel-number evidence. Run the existing
`wokker_iiko_map.py --report-only` first and review unmatched/ambiguous counts
and any cross-organization conflicts. Do not infer identity from a name or from
an attendance row. If source evidence is missing, keep the current expiry.
After explicit review, build a **new private file** with no more than 90 days
of verified validity and compare changes with the previous approved map locally.
Never paste IDs, keys or maps into chat. Only replace the protected server value
with separately approved deployment. The verified validity endpoint is part
of the cache scope revision, so old snapshots do not establish coverage for
a new generation; missing fresh data is expected until the authorized normal
collector obtains it. Do not widen/request extra upstream work merely to make
the numbers look complete. This is separate from changing the operation gate.

The diagnostic counts active gated points only. Inactive or missing gated
points are counted separately without their names; the gate itself is unchanged.
Fresh snapshot counts describe measured cache age, not complete staff coverage.

### Runtime collector diagnostics

When the already enabled warm-up collector skips a cycle, its regular logs use
the existing `iiko_roster_diagnostic reason=...` format and a fixed, five-minute
per-reason throttle. `warmup_started`, `warmup_no_due`, `warmup_waiting` and
`warmup_published` are informational. A missing worklist read
(`warmup_worklist_unavailable`) differs from an ordinary not-due gate.
`warmup_point_unavailable` is paired with a separate throttled
`warmup_point_unavailable_*` subtype from the same initial parser call: network
disabled, invalid clock, missing/window/conflicting/invalid map, unmapped point,
invalid credentials, missing validity metadata, date changed, or unknown.
This preserves the generic marker and existing parser codes even when another
parser code is already throttled. An unmapped point is not proof of network-wide
failure. No raw reason is copied into log text; `warmup_no_eligible`, `warmup_cache_unavailable`,
`warmup_source_unavailable`, `warmup_scope_changed`,
`warmup_projection_mismatch`, `warmup_publish_failed`, and
`warmup_tick_failed` identify a bounded stage without keys, personal details,
credentials or arbitrary exception text. The codes do not identify a point,
prove the full network is covered or distinguish every upstream issue.
No new provider request, retry, gate change, configuration change or activation
is introduced by this instrumentation. Inspect the cache-only report and
verified mapping window independently before changing any production setting.
