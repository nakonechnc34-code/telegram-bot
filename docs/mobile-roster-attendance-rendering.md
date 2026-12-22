# WOKKER Schedule: mobile attendance projection (disabled frontend foundation)

This review depends on the mobile day view PR #472. The server does **not** emit
the optional projection below; production remains plan-only. Browser fixtures
provide synthetic payloads in tests only. There are no new endpoints, flags,
credentials, scheduled jobs, database or production actions. The separate offline
model in #473 can supply positive arrivals to a future explicitly authorized server
adapter. Neither PR connects to iiko.

A later server adapter must perform the existing schedule authentication and the
requested active restaurant scope check, and only emit attendance for today's
server-selected Moscow date. It must use complete fresh official data, exact
stable ID mappings and already authorized display names. An unavailable plan
must not produce an outside-plan claim. Subsequent server work must not hold
database transactions open while reading a remote source.

The optional property on a **single day** of the existing protected roster
response is `attendance`, version 1. Its ready shape is:

```json
{
  "version": 1,
  "state": "ready",
  "date": "2026-12-25",
  "restaurant_key": "test-location",
  "as_of": "2026-12-25T09:00:00Z",
  "planned": [{"shift_index": 0, "arrived_minute": 542}],
  "outside": [{"name": "Тестовый сотрудник", "position": "Кассир", "arrived_minute": 603}]
}
```

`shift_index` is a zero-based reference to the **same response's** ordered
published `day.shifts` item, assigned by the trusted server via stable
employee IDs, never by name. If one employee has multiple planned rows, attach
the arrival only to a uniquely selected planned shift or omit the attachment.
Leave external and internal employee identifiers out of browser payloads.
`arrived_minute` is the minute since midnight in Moscow. `as_of` is the
time of the official completed snapshot, in UTC, not the time it was rendered.
No fabricated facts, payable hours, or departure field are allowed.

Without an explicit recognized projection, no integration UI appears.
Malformed/version-1 unavailable/stale snapshots keep the planned card and may
show a neutral unavailable message. A ready snapshot only displays positive
arrivals and a nonempty `Вне графика` section. Missing rows, stale reads and
future or currently unverified dates never imply absence, lateness or checkout.
No iiko data is retained in browser storage.


## Snapshot-first refresh (stacked on independent plan loading)

The first current-week request remains `plan_only: true`. Current-day attendance is then requested with `snapshot_only: true`: this performs one scoped PostgreSQL generation read, never an iiko operation, budget lease, foreground intent or refresh. A fresh positive or verified-empty result is final for this visit. A missing result or a positive retained result additionally authorizes one foreground refresh through `refresh_snapshot: true`, subject to existing shared budgets/hold/cooldown and bounded waiting retries. A retained positive generation is eligible only between 5 and 15 minutes, on the same Moscow observation day and exact currently authorized map/employee scope; stale empties never qualify. Positive events are labeled as last received observations at the displayed time, with no present-tense coverage metric, no zero or absence inference. A failed or waiting refresh can retain the positive generation only after obtaining and revalidating it again on the server. Day re-entry asks the server, not a local stale replay. Nothing fetches historical dates proactively. No budget or freshness setting is changed, and legacy clients never request this mode.

At 35-second minimum warm spacing, fifteen points need at least 8m45s for a round. A five-minute fresh window cannot cover them all simultaneously; the retained data window is not a freshness guarantee. Tests distinguish plan-visible-before-provider, fresh cache-only (zero provider calls), stale positive then refresh, stale empty, expired, access rejection, and a 15-point synthetic PostgreSQL rotation. Actual physical-device latency needs measurement after approval and release.


## Bounded current-day DTO

The mobile client now uses `snapshot_day_only: true` for its fast current-day cache request. The older `snapshot_only` full-week contract remains available. The new path never calls the full-week projection, iiko client, lease/foreground budget, warmer or diagnostics. On a miss it uses one bounded REPEATABLE READ transaction; a hit uses a second compact current-day read with the same locked actor/session, restaurant, eligible employees, plan and scope, and takes the newest validated generation from that final pass. Both passes use same-connection tuple and mapping cursors and preserve SELECT FOR SHARE row locks. Role revocation/DB failure returns no protected data. The selected-day DTO contains the exact key, date, current plan and attendance projection together; the client replaces the whole day, not the indices over an earlier plan. If scope or day changes between passes, return only the re-authorized plan. Actual latency requires a device measure; the regression asserts 1/2 scoped transactions and zero provider calls, not elapsed network time.

Technical timeout/database/configuration-change returns a separate no-store 503 with no payload, attendance or coverage; 401/403/404 removes the denied view. The client clears prior factual fields and can retain only the plan already authorized for the exact current live selection. Re-entering the day requests a new protected cache read. Statement timeout bounds an individual SQL statement, not full endpoint wall time.

### Opt-in selected-day refresh (PWA pilot)

The cache-only controls stay cache-only. When the existing current-day UI already needs a provider refresh, a real, currently authorized superadmin with a valid mapped point may negotiate `refresh_today_only:true` and the exact Moscow `work_date`. This replaces the existing week refresh, never adds a second source request. No changes to history, native Android, scheduled workers, API limits, freshness/retention, or audience.

Off by default: `WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED=1` also requires the enabled network, shared snapshots, account hold and point/global operation gate and their existing valid scopes. Without negotiation the old route remains. No schema change. To roll back, remove this flag; a request negotiated before deactivation is rejected. Frontend and API are not a cache of private data.

The initial plan/ACL, immediate pre-provider check after permit/ticket, and the final locked authorization each cover only the selected point/day. Provider I/O never holds the DB transaction. A complete observed result may publish only with an admitted generation, under the final current point/actor/eligibility and plan checks; a concurrently newer generation wins. Verified empty, unavailable, waiting and retained dated positives are distinct. A changed plan/employee set returns at most the newly authorized plan without prior factual indexes. A DB error never falls back to iiko; a denial clears the view. The separately displayed core count is diagnostic, not attendance.
