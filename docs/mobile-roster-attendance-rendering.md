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
