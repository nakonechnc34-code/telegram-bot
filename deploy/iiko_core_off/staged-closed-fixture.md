# OFF staged source protocol: closed-date pair (synthetic only)

The two identity attempts from #983/#985 remain in the durable ledger.
#986's independently witnessed custody file and pin are mandatory. This PR
does not add real credentials, an operator command, a network route, a
grant, a scheduler, a publication or an application reader. The executable
default prints STAGED_CLOSED_FIXTURE_OFF_NO_PROVIDER_NO_DATABASE.
The actual mock TLS transport is only in the test.

## Why this differs from #977

#977's three reports cannot fit the existing 600-second OLAP bucket into
its 70-second limit or the original 44/48-second metric checks. It is
unsafe to silently lower pacing or to store a provider JWT on disk for
restart. The test models a separate bounded, newly approved historical
closed-date pair and re-authenticates once per stage; the old token is
not reused, stored or printed. Eight additional permits (not six) with
two identity permits retained:

| Stage | Calls | Earliest window (after eligible first auth) |
| --- | --- | --- |
| metadata | auth + exact SALES column catalogue | t0 |
| revenue | auth + grouped NET | t0+600s |
| hour | auth + independent NET/receipt/discount | t0+1200s |
| payment | auth + grouped NET/receipt | t0+1800s |

Each stage observes actual durable account, auth, metadata and OLAP
not_before values and account=2s, bucket=600s, lease=60s, ledger_limit=1000.
Every request uses its own existing GateCore permit. A preclaim wait
is not an HTTP retry. The fixture proves early refusal and simulates
elapsed time by aging only disposable fixture deadlines between phases.
It does NOT claim to have waited 30 minutes or observed actual quota.
The production gate code is unchanged; no deadline ageing command exists
in the production path. Actual numeric provider capacity remains unknown.

A separate short-lived token is deliberately reacquired within each
stage for process-restart safety (only 2 calls per stage, not a second
collector). The new permission would need explicit owner approval for
the exact 8 new calls, exact dates/restaurant, immutable source revision,
operator fence for the entire 30+ minute window and genuine quota/route
documentation. Old two-call consent does not cover it. Token lifetime
and each lease must cover a single bounded phase; any uncertainty HOLD.

## Source and restart contract

Today is always rejected; this is a closed two-day pair so the existing
unchanged original report parser can be tested on a historical range.
A closed date alone is not proof of immutability (accounting corrections
can occur). Fixture grants pin an independently specified synthetic
source revision, closing cutoff in Moscow time, and exact four response
digests. The fixture mock has a frozen independently constructed corpus.
Neither real iiko revision/cutoff support nor equivalent authenticated
source proof is established. Do NOT manufacture the source revision,
treat a local hash as upstream proof, or call today's different reports
a coherent snapshot. If there is no verified same-cutoff source even
for yesterday, real closed data is HOLD as well.

The synthetic SQLite FULL synchronous transaction reserves exactly one
stage before any new request. Completion requires precisely two new
complete non-limited attempt IDs in the actual PG17 gate. Every next
stage checks the exact cumulative ledger, original custody IDs, account,
revision, mapping and unchanged limits. Reopening the journal after
a completed stage is a no-op; reserved/unknown, unexpected attempts,
expired grant, digest/revision mismatch or source incompleteness is
terminal HOLD. No automatic retry or clearing the old journal.
No credential/token persists. The simulated journal is private; only
synthetic rows tested, no crash-of-host or real durable media attestation.
A real adapter needs separately reviewed protected durable journal,
authenticated source receipts, independently qualified role/ACL and
exclusive whole-window ownership (each fixture stage holds original
batch lock, intervening unexpected attempts cause HOLD). It needs a
native token-expiry proof and no external caller race.

Only when all four phases match pins do we feed the captured synthetic
response bodies into the existing parser OFFLINE, verify its generated
queries, exact checks/discount/payment reconciliation and normalize
the closed pair. No provider traffic during replay and no invented zero.
The result is FIXTURE_CLOSED_PAIR_NOT_PUBLISHED, never current/fresh and
never accepted as #982's STAGED_ONLY_NOT_PUBLISHED current pair. #982
must remain unchanged for the live current source; a later independently
reviewed historical publication contract could use #976, with a precise
historical provenance type and disjoint new batch IDs. Keep 2 prior
identity + 8 new attempts distinct, not ten interchangeable permits.

Real cutover and source reading require their own positive current
authority; no production/VPS/main/Amvera operation is part of this PR.
