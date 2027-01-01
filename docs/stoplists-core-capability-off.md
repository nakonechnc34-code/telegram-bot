# Common CORE stop-list capability (OFF / real runtime HOLD)

Stacked on #1058 b166d2ab9595344ad552c595589261b236541351 and #1039
d7926c890de8bd2355df6a006b661c4f23e810d5; reuse exact existing owner plan
#818/#862, durable worker #940 and staged guard #1022.

This source adds a real disposable PG proof using the exact same GateCore
account/ledger as Sales. It adds neither a separate provider client/credential,
auth token cache nor independent budget ledger. No provider, Telegram,
production or startup. The existing external worker remains OFF/HOLD.

## Scoped demand and one common owner

The prior #1058 pure planner accepts only the existing current saved owner
plan, canonical active (not office/closed) restaurant keys, independently
qualified Cloud mapping and a read-only account/bucket mirror. The new
capability consumes exactly its planned-only future intent. No use of
recipient or route config in the common source. Admin's monitor boolean,
daily local summary time/days, territory and restaurant choices remain
unchanged and OFF. Desired 5-minute poll is demand only; no provider quota
or guarantee. The actual existing account timing (2s/account, 600s/bucket,
60s lease, 1000 cap) remains authoritative; this branch only uses disposable
PG fixture limits. No duplicate call per destination/restaurant.

The capability requires a separately verified exact organization UUID ↔
canonical restaurant key ↔ terminal group UUID dictionary cache and binds
the plan's authority revision to the same core account revision. Cached
active/sleeping groups must exactly equal the approved sets; no extra or
guessed groups. Cache freshness is independently verified and bounded in
fixture to 30 minutes, not POS freshness. The old dictionary discovery
methods (organizations/terminal_groups) belong to common core dictionary
lane, not this poll. Both share the same 600s dictionary bucket and the
current token binding TTL is 300s, so do not chain them in one unqualified
batch or refresh credentials independently. A future unified scheduler must
admit each discovery and token renewal under the same owner/bucket policy.

At most two central reads per scoped poll: terminal_groups/is_alive then
stop_lists (only explicitly alive groups, exact returnSize=true). The
existing GateCore claim commits first and returns exact account/revision/
owner/request/lane/method permit. Deterministic phase request UUID from
the existing durable scheduler poll UUID prevents replay. The synthetic
broker callback receives permit and fixed JSON geometry only, never token.
Future actual common core owner must supply its own bound valid token,
same protected account and actual approved quota/relay. Any held, missing
bucket or busy account prevents physical read; 429 is recorded on same
account and blocks Sales too. 401/403, malformed/unknown response,
authority withdrawal or unconfirmed completion hold/no retry.

Reuses original #818 STOP/LIMITED/AVAILABLE parser and #1039 candidate
handoff. Availability is not source freshness; even HTTP 200 remains
candidate-only, not a publication/alert. Missing or sleeping group never
clears prior stop. Only separately verified complete present (including
explicit empty) group may produce STOP→AVAILABLE; first baseline is silent.
Independent product/size catalogue and POS freshness proof still required.
Existing #940 worker must revalidate exact owner plan revision, recipient,
group snapshot, persisted outbox, fenced writer, no duplicate/uncertain
replay in its own transaction before any later alert. Existing formatting
and historical summaries preserved.

## Actual runtime explicitly not enabled

Current actual standing revenue-only root policy/relay (e.g. #1065) has
no_stoplists=true and four exact Sales paths. Do not edit that path or add
a second provider process. Actual shared account still needs independent
review of owner Cloud scope/mapping, availability and stoplists method
buckets on the SAME ledger, dictionary/cache schedule and token lifetime,
new root-reviewed single-owner policy, exact private relay path and secure
source-to-consumer storage/role, actual POS source freshness/catalogue,
recipient/dispatch proof and explicit owner activation. No live migration
or instructions to bypass old held state. Existing source #1022 runtime
guard stays untouched. This branch's capability refuses even a real
GateCore instance: only exact disposable fixture Gate is accepted.

Focused tests prove same shared account Sales/StopLists contention, same
permit identity, no separate AUTH, two read geometry, duplicate phase
rejection, missing bucket, 429 cross-lane hold, revoked authority and
unknown/missing preservation vs independently qualified explicit removal.
Existing #940/#1039/#1058 tests continue on disposable PG only.
