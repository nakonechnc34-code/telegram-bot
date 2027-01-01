# Existing StopLists plan to unified core scheduling intent (OFF)

Based on #1039 d7926c890de8bd2355df6a006b661c4f23e810d5 and #940
84067ca56c135da233629f075edf22d6c6b1d5f5. Do not copy production plans into
fixture tables, re-enter recipient information, or replace existing owner
configuration. The draft flags are plan choices, never send authorization.

## Existing sources and migration boundary

| Source | Exact Git object | Relevant contract |
|---|---|---|
| #818 ce720b3a54ffed373bc311983e4cac393c54b39a | routes/stoplists_draft.py 34cd6a9202d80e91436d507752a4daa7200fde5c; frontend/admin-stoplists-draft.js 89ddc43bf8d158ecf2d6e9795f95c54658a54c28 | Existing dual mode choices and saved owner drafts. |
| #862 1dc0ec825f834692fad6dd42864a702c86225074 | docs/sql/stoplists-plan-drafts-same-owner-review.sql 448029f17d0571585bddfa5e2a798e78b3be9a85 | Existing scoped forced-RLS plan_drafts, independent NOLOGIN roles; no new DB role here. |
| #1039 d7926c890de8bd2355df6a006b661c4f23e810d5 | routes/stoplists_draft.py ccdffe3adcb93c159ef9049e5041ef64548536df; frontend/admin-stoplists-draft.js 36cd7ff477d7744ebb02ce0a195243e2e6f78011; utils/stoplists_schedule_preview.py 3fe2218caa0047841ee2b7cc0045b931626db9bf; utils/stoplists_multi_route_fixture.py a66ea5876c51a34a2e70d56e45d0071fe7eabe21 | Exact current owner-only route, plan validation and fenced candidate consumer. |
| #1050 fb2bc06a0c125f2fa618e4fe7c79185e48bd7800 | deploy/iiko_core_off/core_network_sales_projection.py 12ce2c06c28679a2b0cf90ca697233da5b7ea7a5 | Active directory cardinality and a private report-scope proof; explicitly organization_mapping_qualified=false. |

The latest actual central checkpoint reported by owner operations has
16 immutable attempts, ledger held/stopped, 14 active local points and
22/28 restaurant-days present. This is report-scope evidence only;
and six unknown restaurant-days must not become zeros. It is not Cloud
organization or terminal group scope. Preserve the existing six-point
stoplist plan (both immediate and daily 10:00 Moscow modes) as saved; this
branch does not read or modify actual records or recipients.

Use exact owner-authenticated existing list_drafts and catalog read paths,
then supply the resulting immutable views and canonical active **local keys**
to the new pure plan_central_stoplists. No arbitrary client values. Old
scope/recipient changes are returned as HOLD, not silently dropped or
reassigned. Admin UI remains original for current release; expose a later
unified bot control panel as a view of those exact persisted revisions and
shared runtime status, then separately authorize activation. For future
Yandex/Vendor/reviews, use their existing dedicated validated plans,
recipients, outboxes and worker fences; do not make StopLists authorization
or recipient proof apply to those domains. Actual implementation of that
cross-module UI and live write/send permission is NOT in this change.

## Common core scheduling/admission

Only the central producer owns the working v2 application triplet and
token cache. No StopLists authentication, credential copy, provider client,
or second admission ledger is added. Use exact current app grant and
[official StopLists read contract](https://api.iiko.help/docs/en/guides/stop-lists/).
Cloud scope discovery uses POST /api/1/organizations and
POST /api/1/terminal_groups, whose identifiers are independently verified;
never reinterpret Sales Department.Id or match by display names.
Availability /api/1/terminal_groups/is_alive is not freshness proof;
item snapshot POST /api/1/stop_lists with organizationIds,
terminalGroupsIds and returnSize=true. StopListUpdate is only a wakeup,
not position data. Product/size names require separately qualified dictionary.

The old gate explicitly maps discovery→dictionary, is_alive→availability,
stop_lists→stoplists. Existing new core ledger has only four buckets at
current checkpoint; adding availability+stoplists to THAT same ledger is
a separate protected policy migration, never a new account/side gate.
Published exact provider numeric group quotas remain unavailable.
Keep current 2s per account / 600s per bucket / 60s lease / ledger cap 1000.
Desired admin 5-minute local poll and central Sales target 180s are not
provider permissions or promises of that frequency. Core plans coalesce
the same read per account, independently cache dictionaries, and never
perform a second read if the prior read remains uncertain. Gate preclaim,
durable owner/revision, not-before, outcome, cooldown/429 and rehold are
checked independently at each actual physical request. Actual 16 held/
stopped must remain HOLD until an independently authorized release.

New helper consumes saved plan view, active local key directory,
independently verified Cloud Plan and a read-only mirror of core ledger
timing (not a grant). It returns counts, scoped producer plan and an
advisory not-before only, never Telegram chat/topic, sends, provider
calls or activation. Exact validity, source freshness and independent
recipient authorization still belong to #940 worker transaction.
A local report plan uses the existing Moscow-date slot and claimed slot
keys; no old-day replay or resending after configuration edits. Unknown
groups remain unknown and multi-terminal ambiguity remains held rather
than false clear. The live core-to-consumer DB role, snapshot provenance,
physical ledger extension/producer, admin live control, alert dispatch
and actual permissions are separately HOLD.

Focused CI uses synthetic 14 active points and a saved six-point plan,
checks unchanged saved row, independent modes, no recipient leakage,
closed restaurant/scope and duplicate route rejection, Cloud mapping HOLD,
existing four-bucket and held account HOLD, 600-second cooldown, and
existing #1039/#940 PG fixtures. No actual provider, data changes,
Telegram, startup, production or main merge.
