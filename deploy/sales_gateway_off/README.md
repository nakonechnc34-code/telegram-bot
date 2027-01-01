# OFF · exact native-owner portal to current Sales link

This branch is a **source-only gateway contract and synthetic proof**, not
a change to the installed #1017 portal or #1016 Sales images. No app
startup, real database, directory/role modification, iiko, Telegram or
external ingress. No current source or historical data fabricated.

## Compatibility and separation

#1017's staged app source is #1009. Its original Sales module and
directory/scope/role predicates match #1007 byte-for-byte; the original
`routes/portal_sales.py` is the exact pre-#1007 revision. The source
packer overlays only the reviewed #1007 native mobile registration and
current assets/contract on a **new parked directory**, plus exact #1002
read-side helpers and this adapter. It checks all relevant unchanged
source files by raw bytes across both histories. Native owner code,
session routes and db.py remain exactly #1009. Do not copy over the
installed source or image. Do not start the full app with these files.

Critical difference: #1009's `db.get_pool(app)` is process-global. The
normal Sales scope path calls that pool; #1009's native login and session
roles have no restaurant directory grant. Mounting the old gateway with
that pool, widening either auth role, or using the migrated/legacy DB is
**HOLD**. This explicit synthetic adapter requires no global pool,
an existing native owner pilot on the same application, and a distinct
read-only peer directory role. It invokes the original
`_sales_restaurant_scope(..., conn=...)` and the existing owner/Sales
predicate; the connection wrapper accepts only the exact active
directory query. No new role grants or permission rules in the actual
system. The test view binds one exact key/name/status; office/closed,
missing or different Cyrillic key denies. It never trusts a client
restaurant, role, header or separate token. Both native session and
directory are rechecked before and after the existing UID/HMAC current
IPC. No source/authorization bypass.

Portal runtime identity if separately approved: UID10003:GID11003
(#1017), only supplemental GID11002 to reach the #1016 reader's shared
private Unix socket. Reader UID10002:GID11002, socket
`/reader/current.sock`, no public ports. The synthetic fixture uses
actual peer mechanics, exact native login/session ACL split and actual
current reader projection. No password/verifier crosses the Sales
reader IPC. The directory role may not read auth or other tables,
modify data, CREATE/TEMP, switch role or connect to other databases.
The proposed directory binding is a new, narrow, **synthetic-only**
contract, not an actual role or grant. Actual current authoritative
directory (not stale copied restored directory), protected source
identity and approval/provenance, exact per-point scope, role/HBA/ACL,
freshness/revision/expiry then separate review are still required.
Actual-source class is refused outright in this draft; there is no
flag to mark the generated test data as actual or activate it.

#1002 exact Cyrillic kernel fixture SQL plus #982 publisher SQL with
exact five `restaurant text COLLATE "C"` declarations (the same
reviewed fixture-only transformation used in #1003/#1007). Test checks
actual PG17.12 table collations, exact synthetic Cyrillic key and
receipt. These SQL files in the package are review-only. They are NOT
a deployed or qualified real publisher, never execute against restored
or actual database. iiko source identity/custody/approval still HOLD;
no second collector or new provider call.

#1011 archive reader physically staged as independent #1016 image but
its grouped read function has **no qualified peer IPC adapter or
native historical UI**. Do not load it in the current gateway, do not
substitute archive/file proof for current or iiko-certified metrics.
Archive route deliberately absent; one previously proved historical
point/day only, full date range and native history still HOLD.

## Park source only, no install or start

From a new detached public source checkout of the exact reviewed
candidate REV, fetch only these public commits:

    REV (final exact candidate)
    4aa7e94b119d3fe9bdafcd80822838a56b9d48f3
    38c948db987a217212dbea432061dd9a2f980855
    f05801a890dabfc709cbf411eaa329b34d9bf803
    86f9120bff7524c1fc996be3bdb57de34e34e5d0
    227291f8b61de73a0f1cd10f67f7c0d0718f45af
    91bd5f0c21343215f4e3d12f1957531e08e708b0
    ea04d99b0763ed3035c176cc9d97c62e947ebe7f

Use the approved public-only token-free delivery process, never broad
Git credentials or source data. The operator itself never fetches.
Destination is an absent child of a root-owned 0700 private staging
directory unrelated to DB volumes/current images.

    sudo unshare --net -- python3 -I deploy/sales_gateway_off/pack.py --park "$REV" "$NEW_PRIVATE_LINK_SOURCE"
    sudo unshare --net -- python3 -I deploy/sales_gateway_off/pack.py --check "$REV" "$NEW_PRIVATE_LINK_SOURCE" "$MANIFEST_SHA"

Output `SALES_GATEWAY_SOURCE_PARKED_OFF <manifest SHA256>`. Records exact
source revisions and byte SHA256s, overlay files and review-only SQL,
including explicit archive/current source HOLD. Check emits only
`SALES_GATEWAY_SOURCE_CHECKED_OFF` for exactly that independently captured
local manifest pin and source bytes. It does not import any
application code, build an image, create a DB/schema/role, mount files
or start a container. Do not apply overlay to the installed portal.
Keep the existing independent #1016 image and #1017 source receipt
checks (their authoritative local pins are supplied separately, never
from fixture or self-generated owner evidence).

Future activation is a separate approved gateway candidate after
native owner authority and real current directory/source proof. Actual
same-origin native portal session only, no new login. No full-route
fallback; the native original `/sales/mobile` and current report retain
their existing paths. Mixed legacy/public Sales routes fail closed.

## Focused acceptance

Hosted synthetic exact source assembly: #1009 native owner split views
taken from its staged SQL text (not applying the actual stage script),
distinct fixture auth/session/directory roles; original #1007 current
mobile and report, actual PG17.12 and current reader with exact #1002
Cyrillic publisher schema. Unix TLS native login, same session and
original mobile route, role/ACL negatives, closed/office/changed bound
key deny, actual UID/HMAC IPC, no generic pool, reader DOWN/UP same
portal/session, stale rehearsal not live, logout during actual IPC
revokes response, immutable source receipt/snapshot unchanged and no
archive endpoint. Tests are synthetic only; no real source, provider,
authority, DB or VPS runtime proof.
