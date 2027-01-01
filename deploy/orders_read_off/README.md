# Orders original standalone read package — OFF

Exact old deployed 65f2deff806eac5ce31913ce66597437baf08af8 UI: procurement.html
fb7ac2318a13bc06faeda2003876a9095032db0e, procurement.css
d765d1f298a7837392083f7bc662b373b5b62e42, procurement.js
d4534a13fc4f4a7ca94910d85d51b74407144b6f. No redesign. Existing
native portal meta + hidden separate login as old portal_original.py;
guard only avoids held write/provider requests. Exact /orders page,
orders.css/js assets and browser mobile responsive behavior. All old
business logic remains in original procurement.operation; no copied
orders or simulated live data. Original old frontend write functions
are retained in source; initial independent read candidate does NOT
authorize executing them.

## Separate read unit

#1018 exact 832737249fc767c5c49dbce81ba7819948f49aab source package;
#1021 exact 88f55ff1453d8c86ae3cac0b3759864ea9e76473 already staged image
wokker-module-read-staged-off:971-af6f10afa0fc-orders, source archive
af6f10afa0fc6d8e1326a20fb523e0754d78bb8e3d319779083ff77ed7030f03.
It contains exact original procurement.py Git blob 5d074f41ec2f5628d0ab4764bf3673674692ee69.
The current portal branch has identical access/operation logic, though
full file differs only elsewhere. Preserve existing source and dependency
layer, no provider, no new dependency, no raw app.py startup.

The Dockerfile is a build-only source recipe over independently verified
actual staged config ID, not a command to build or run on production.
Trusted build context is ONLY orders_read_contract.py and
employee_orders_peer_off.py plus Dockerfile from this exact commit, regular
0644 files. Base tag must be checked against exact root-protected #1021
receipt and Docker metadata before any separate approved build. No RUN,
network or host data. Existing guard remains default OFF (exit78); user
10007:11007, expected future 256 MiB/0.25 vCPU/96 PID, network none, readonly,
cap-drop ALL, no-new-privileges. No runtime entry auto-starts. An actual
private listener, DB factory, role/peer receipts and host startup remain
HOLD, exactly as CONTROL's separate rollout, not covered by this source.
Do not start old synthetic #971 entry on real VPS.

## Exact native scope and data

Original #944 ten security-barrier projections and #971 scoped reader.
The module verifies exact role, DB OID, no broad public schema or
membership, read-only transaction, ten view/column ACLs, zero write grants.
Only disposable fixture role orders_ci_reader, orders_reader_ci accepted;
real binding deliberately rejected until separately reviewed. The new
private protocol uses Unix /orders/read.sock, exact peer credentials
UID10007↔central UID19002, one-shot nonce HMAC and bounded JSON. No native
session cookie, password, token, caller headers or provider credentials
enter the read unit. Reader re-reads current actor and old access()
restaurant scope in one repeatable-read transaction. After response,
central rechecks native principal, then independent live scope digest,
then native principal again. No legacy/local fallback. Existing role
policy preserved (owner, territorial and shift manager only, no HR/RP/
guest); no new assignment rights. Historical TU behavior unchanged from
#944, no widening current scope.

First five original #944 reads setup/history/form/territory_queue/summary.
Additional original UI reads supplier_choices, supplier_routes and
owner-only configure action catalog/templates share the same exact ten
projections and are tested with synthetic real PG17. Legacy operation()
requests FOR SHARE for every configure action (even these two reads);
reader explicitly rechecks original owner access without locks and calls
exact original _configure read branch only. No extra DB write/lock grants. No configure write,
supplier account keys, export, submit, correction, matrix save, approve,
share, sent, archive/restore, invoice or provider endpoints. The legacy
buttons are not permission: held actions return 403 before network and
are absent or denied by the server, no misleading success. Later write
unit must preserve existing immutable submitted orders and append-only
corrections, role/transaction/idempotency and separate approved authority.
Existing #1026 write admission work is not a grant. No data migration.

## Native integration / private shadow next

Add OrdersMount only with existing exact native employee session backend
and separately reviewed actual reader binding. Its workspace_filter
returns canonical /orders only when original module link was allowed;
do not widen role or matrix. Mount READS and POSTS exact sets in current
launcher and ingress; never register old broad register_orders concurrently.
Explicitly skip legacy Orders registrar (including supplier/invoice paths)
when isolated mount selected; new mount rejects direct duplicate paths.
Existing favicon owned by central portal. Native authenticated page/assets
and APIs all checked, anonymous 401, held routes 404/400.

First closed shadow must use separate protected socket/role with the
existing native central cookie authority; exact current Android/Sales/
CONTROL/Tabell profile must be independently requalified before any
shared portal/Caddy changes. No change to those components in this PR.
Current actual root-only orders projection role/HBA/ACL, live source
catalog, exact immutable image and private scope parity remain HOLD.
Source-only synthetic PG17 and browser tests do not certify live data.
