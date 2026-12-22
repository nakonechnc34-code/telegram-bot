# WOKKER Schedule: separate iiko pilot transport

The transport has no production caller, runs no scheduler, writes nothing, and is
OFF by default. It targets the official iikoCloud attendance read, not Sales,
terminal sessions, payroll, or BioSmart. A signed-in PowerShell read returning
EMPTY confirms that the route allowed a read, not that open iikoChain attendance
arrives in this tenant.

The following **new** environment variable names are used only by this transport.
Do not place their values in chat, logs, screenshots or Git:
- `WOKKER_IIKO_ROSTER_ATTENDANCE_APP_ID`: dedicated app ID from the iiko developer portal.
- `WOKKER_IIKO_ROSTER_ATTENDANCE_CLIENT_SECRET`: that application's private secret.
- `WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY`: organization key explicitly authorized
  for this app and the approved attendance scope. The transport does not look up
  any existing Sales variable or derive credentials.
- `WOKKER_IIKO_ROSTER_ATTENDANCE_PILOT`: private JSON containing **exactly** the fields
  in this synthetic example. Use the tenant-verified IDs, not the example.
- `WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED`: omit or set `0` until a reviewed integration
  and explicit approval permit a pilot. `1` is insufficient by itself: all mapping,
  current Moscow date, caller authorization and credentials are also required.

```json
{"source":"iiko_cloud_attendance","restaurant_key":"example","organization_id":"00000000-0000-4000-8000-000000000001","employee_id":"00000000-0000-4000-8000-000000000002","attendance_type_id":"00000000-0000-4000-8000-000000000003","wokker_user_id":41,"date":"2026-12-21"}
```

The caller is responsible for a still-active authorized supervisor, active
restaurant and its mapped employee, and passes the trusted WOKKER IDs. The
adapter never sends WOKKER internal IDs upstream. Pilot scope expires at the
end of the configured Moscow day and cannot query another employee or restaurant.
Verify the iiko organization ↔ WOKKER restaurant and iiko employee ↔ WOKKER employee
mapping using dedicated authorized configuration. Confirm the type means presence.

One invocation is a bounded read: official HTTPS only, TLS verification, no
redirects, proxy credentials, retry, body logs or payment details. Response
is usable only with consistent paging and fully validated rows. A complete,
fresh, scoped snapshot with zero rows is `empty` (for this pilot only);
client can say «Отметок пока нет» in this pilot context. A missing, stale,
unconfigured, partial or failed response is unavailable; never label a person
absent from either state. Pass positive rows to the offline #473 projection and
recheck local authorization before rendering; no synthesized checkout or hours.
Before exposing production reads, add a separate rate/call budget and avoid bursts.
