# Dedicated Sales preview evidence role (offline / not source runtime)

Stacked on #781 (read-only inspector), independent of #767/#774 (guard DDL
explicitly grants no runtime ACL). This is only a dedicated diagnostic login.
It never receives source credentials, transport, permission to call iiko,
guard write grants, legacy scheduler writes, startup configuration or activation.
The future source/permit worker role is a separate review, not this role.
No production DDL/login or iiko request has been performed.

## Exact isolated role plan and rollback

Use the paired SQL files [install](sql/wokker-sales-preview-probe.sql) and
[reversal](sql/wokker-sales-preview-probe-reversal.sql). They create a new,
fixed dedicated NOLOGIN role (duplicate name aborts, never reuses or resets an
existing role) with no membership, inheritance, BYPASSRLS, superuser, database,
role or replication creation. Only CONNECT on the selected database and
USAGE public plus six explicit SELECT projections are granted; the existing
schema and its PUBLIC/API/other-role grants are not modified. Role defaults
constrain ordinary diagnostic sessions but are not privilege enforcement:
the isolated test overrides read-only and still cannot mutate any of the six
tables. Source field names/code are necessary for the existing inspector
predicate; this is column-bounded, **not** a row-bound/opaque view. No raw
receipt data, restaurant email, card mapping JSON, import/attempt IDs, or
other table reads are intended. Application result is aggregate only.

For a future independently authorized operator, **first** rehearse in an
isolated PG17 clone, inventory the actual DB/role/default ACLs and all public
schemas, relations, columns, sequences, functions (including SECURITY DEFINER),
external connections and RLS policies. PUBLIC privileges are effective and
cannot be individually denied; unexpected PUBLIC rights are a blocker.
No broad PUBLIC revoke, no disable/bypass of RLS, no change to existing
application roles or schema. Exact relations must have the needed columns;
if any base relation has effective restrictive RLS, #781 cannot establish
complete schedule visibility and stops instead of modifying policy. Do not
reuse a high-privileged pool/application role or Supabase API-facing role.

Only after independent approval of exact database, role, owner and ACL plan,
the actual owner would run from the selected database maintenance session:

```sh
# OFFLINE example; replace the service name with an independently reviewed
# owner connection, no embedded credential; confirm database/identity first.
psql 'service=approved_owner' -X -v ON_ERROR_STOP=1 -c 'SELECT current_database(), current_user'
psql 'service=approved_owner' -X -v ON_ERROR_STOP=1 -f docs/sql/wokker-sales-preview-probe.sql
```

This leaves NOLOGIN. Before enabling the dedicated role, verify effective
privilege inventory (include role membership, DB CREATE/TEMP, schema create,
grant options, objects outside the six column grants and RLS). The isolated
fixture does not prove a real deployment's effective grants. Only in a
separately approved short test window, credential via an authorized secret
manager, use the owner psql session to run `\password wokker_sales_preview_probe`
and `ALTER ROLE wokker_sales_preview_probe LOGIN;`. Open a **direct fresh
independent login**, never SET ROLE in the application's privileged connection,
verify session_user=current_user, expected DB, exact search path, and no
excessive rights; call #781 inside the bounded read-only transaction and
roll back. Do not print the source inputs or role credential. If guard
relations do not exist the expected result is missing_guard_schema;
the future guard grants/policies under #767/#774 need separate exact scoped
review; neither creating them nor granting visibility is included here.
Even success is evidence only and always allowed=false.

To reverse: first `ALTER ROLE wokker_sales_preview_probe NOLOGIN;`,
stop only this diagnostic client, prove its sessions and connections ended
(aggregate count from pg_stat_activity for this role), retire the dedicated
credential, and execute reversal SQL with approved owner on the same DB.
It revokes only the exact grants and drops only this role. No DROP OWNED,
CASCADE, blanket revoke, data changes or force. Unexpected dependencies or
nonzero sessions stop and require separate investigation; never close another
consumer. In the isolated test the role is removed and fixture data retained.

## Ownership reconciliation matrix (independent admission blocker)

This is candidate code-path inventory, not proof of actual deployment ownership.
At the latest authorized read-only aggregate on main 3a3c851e: 0 running, 0
expired running, 0 paused, **2 due** legacy schedule entries. Those two can
start after the snapshot; do not cancel/delete/retime them or treat absence of
a running row as exclusive ownership. Another read-only snapshot will not
eliminate the race.

| Candidate consumer | Evidence needed before serial admission |
| --- | --- |
| Sales background / sync / resync / history | utils/iiko_sales_worker.py, utils/iiko_sales_resync.py, utils/iiko_sales_history.py, scripts/sales_iiko_history.py: inventory actual deployments, schedules, scope and both due jobs; approved verified drain/handoff. |
| Manual Sales preview / history check / receipt evidence | scripts/check_iiko_sales_access.py, utils/iiko_sales_check_history.py, utils/iiko_sales_order_evidence.py: confirm all callers and no direct uncoordinated transport including operator tools. |
| Sales product/rating | scripts/check_iiko_sales_rating.py, utils/iiko_rating_worker.py, utils/iiko_rating_preview.py, utils/iiko_rating_cash_check.py: map actual account/transport; independent scope if proven, otherwise same gate. |
| Staff roster/attendance/identity/network | routes/schedule_iiko_network.py, routes/schedule_iiko_pilot.py, routes/schedule_iiko_refresh_day.py, utils/iiko_roster_network.py, utils/iiko_roster_pilot.py, utils/iiko_roster_link_read.py and utils/iiko_identity_verify.py: enumerate actual provider-facing calls including foreground/manual refresh and warmup. |
| External iiko consumers / cron / other deployments | Owner-confirmed complete inventory, account scope, verified old instance retirement and remote in-flight completion; local timeout/kill or absent rows do not prove retirement. |

Exact startup paths on main 3a3c851e, `app.py:1049–1073`: card modes
`IIKO_SALES_ENABLE_CARD_SYNC` and `IIKO_SALES_ENABLE_CARD_IMPORT` are true only
for the string "true" (case-insensitive); either conflicts with the presence
of the legacy `IIKO_SALES_PILOT`/`IIKO_SALES_MAPPINGS` or with each other.
Legacy startup chooses `IIKO_SALES_ENABLE_NETWORK` when mappings are present,
otherwise `IIKO_SALES_ENABLE_PILOT`. Do not inspect or disclose the mapping
values merely to establish presence. Card import independently enables the
rating worker when `IIKO_SALES_RATING_SYNC` is true; **unset means true** by
default. Separately `app.py:777–778` registers roster_warm_context;
roster flags include `WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED`,
`WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED` and foreground
`WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED`. The latter also requires account
hold and operation gate enabled; a hold/cooldown is not admission. A read-only
flag inventory does not identify every active process or external consumer
and is not a request to change any mode.

Actual supported source owners must share a durable serial admission protocol
in the same exact account scope and approved transport; maintain unknown
permits without TTL takeover until individually proven terminal. The
read-only diagnostic has no capacity to claim, fence or reserve anything.
Only then, separately approve one actual closed-day check with existing
independent hourly/payment and receipt-identity evidence. Nothing in this
plan enables Sales source reading or changes any existing feature flag.

Isolated PG17 CI extends #781's fixture with actual separate password-backed
role connection, exact defaults, stored metadata read, negative column/table
access, negative writes even in a writable transaction, aggregate outside-table
ACL check, and explicit role reversal. It does not claim production role
configuration, full actual catalog, source, exclusivity or deployment evidence.
