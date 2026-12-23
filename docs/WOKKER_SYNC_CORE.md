# WOKKER Sync Core — isolated prototype

22 December 2026. **Not installed in production.** No real employee data, credentials, API calls or database changes. `python -m unittest -v` executes virtual-clock simulations.

## Goal

Serve protected mobile screens from a validated cache immediately and refresh data in the background without creating extra provider load. Initial integration: Wokker schedule actual attendance. Other domains (Sales, orders, directory) use their own scope and freshness policy; if sharing a provider/key/group, they must use one budget and one backoff.

## Rules

- One immutable key identifies domain, restaurant, selected Moscow date and exact mapping/config version; serving rechecks current account and current restaurant/employee scope.
- Fetch only complete, bounded paginated snapshots. Keep last complete result on error; distinguish stale, unavailable and verified empty. Never label stale empty as absence. Display timestamp; facts from stale results are not current confirmations.
- Refresh starts no faster than the current 30-second app gate; per point 300-second cooldown; priority for selected point, but cold points fill before cached refresh to prevent starvation. Existing provider 429/Retry-After takes precedence.
- One provider budget covers all cooperating domains within a process. Production adapters also need a process-shared coordinator (distributed lease / existing scheduling worker coordination), not a new independent loop per replica. No new or lowered request limit.
- iiko public attendance/list accepts one organization per request. With 15 approved points and 30 seconds between starts, theoretical cold fill minimum is 420 seconds after first start; repeat-cycle floor 450 seconds, not counting provider latency, pagination/limits and Sales. Current 5-minute freshness remains; older positive snapshot clearly marked stale and never interpreted as currently confirmed.
- No identifiers, personal data or secrets in diagnostics. No persistent raw employee payloads. Scope change invalidates snapshots. Shutdown cancels active tasks.

## Integration sequence

1. PR #509 reduces authorization round trips using one exact credential-bound token in memory. It also restores current mobile schedule selection after foreground; no background warming.
2. Share existing protected mapped-worker eligibility and week projection with a private today-only worker service function; return IDs only, no user/session key. Default off. Ensure worker scope (15 points, 43 exact mappings at this time) is explicit and expiry checked.
3. One coordinator for existing foreground and background reads with same provider budget. Before connecting Sales, account for its method-group limits and working retry/backoff; do not make Sales slower or disable error protection.
4. Add safe warm-start and last-good read cache, freshness labels and live telemetry (aggregate queue wait, provider latency, cache hit, partial/error). Prove authorization changes, dropped mappings, date rollover, missing plan, stale historical and active scope on protected Postgres/browser tests. Roll out only on explicitly approved scope and release; no network activation without approval.

## Foundation and first opt-in runtime step

`database/iiko_sync_core.sql` is an explicit provisioning schema, **not** a startup migration. `utils/iiko_roster_sync_store.py` contains atomic, generation-fenced positive snapshot and verified-empty primitives. `utils/iiko_roster_sync_budget.py` provides a short committed distributed claim/finish protocol for each real transport invocation, including a 429 hold. `routes/schedule_roster.py` shares existing actor-bound admission queries with a today-only service helper gated OFF. No background worker, new route, DDL or provider call is started by importing this candidate. All schema application in this change is confined to the isolated PostgreSQL test.

A runtime integration must re-check the real current superadmin and exact point/eligible scope before and after each shared-cache read; stale positive results require explicit timestamps in the UI and stale empty must be shown as unavailable. Database clock monotonicity across replicas is not guaranteed by PostgreSQL; before activation, verify clock synchronization and topology. The 30-second global window is an existing conservative WOKKER constraint, not a quoted iiko numerical limit. Do not blindly apply it to unrelated method groups or shorten it without evidence. Test every HTTP/page and explicit 429 propagation before enabling the warmer. A production rollout requires separate approval of retention, worker scope, schema and startup switches.


### First runtime integration (disabled by default)

`WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED=1` selects an optional shared PostgreSQL cache only for the existing verified superadmin pilot. The current point/map/credential validity window and authorized stable IDs bind the scope; old local cache keys cannot cross revisions. Recheck real superadmin and current eligibility before returning any result. Fresh positive and verified-empty snapshots only; stale results miss and follow the existing bounded route. Publish only validated network results with a ticket issued before I/O, never a process-local hit, and retain the original fetch timestamp. If the optional schema is absent, use existing foreground reads at the existing rate, not a second request. No new background warming or shared transport activation. Do not enable until explicit schema provisioning, cleanup scheduling, current authorization and retention policy, and isolated PostgreSQL/browser checks are complete.

Foreground operation admission: WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED defaults OFF. Explicitly provision WOKKER_IIKO_ROSTER_OPERATION_SCOPE (opaque UUID), its budget row and allowed point rows. Never insert on request. 30 seconds between operation admissions, 300 seconds per point across dates; existing bounded pagination stays inside the same 12s operation. No automatic worker or warmup: before enabling warming, Sales/other consumers must honor shared account 429 holds, ensure post-pilot cleanup and role/expiry revalidation. Unknown schema denies operation while gate enabled. No credentials in coordination data.

Shared account 429 feedback defaults OFF. Provision one opaque WOKKER_IIKO_ACCOUNT_HOLD_SCOPE per actual key before WOKKER_IIKO_ACCOUNT_HOLD_ENABLED=1. Sales is not subject to roster permits. DB read failure denies opted-in HTTP calls; DB write failure retains a local hold, not a cross-replica guarantee. In-flight requests may complete. Clear an indefinite hold only after investigation, including restarting affected processes. No automatic warmup.

Warmup is opt-in: WOKKER_IIKO_ROSTER_WARMUP_ENABLED=1 also requires shared-fresh, operation admission and account-hold enabled, provisioned rows and a valid current map. Start a single designated warmer where possible. One point/tick every 35s, today only, sorted round robin, no worker when disabled at startup. Foreground demand holds priority for 45s; an already-running HTTP operation cannot be preempted. Operation and point gates apply across replicas. Fewer cold waits are an objective, not a measured SLA. Do not enable until all Sales/roster replicas share account hold and provisioned account, and the secret owners attest they refer to the same actual credential. Avoid overlapping rollout/cold workers. Removal after pilot must include expired-row cleanup. No raw employee names, remote payloads or credentials persisted.


## Reconciliation contract (next incremental step)

The currently deployed attendance and Sales workers have separate acquisition,
normalization and persistence paths. The shared provider hold protects iiko from
excess requests but does not itself reconcile the domains. Do not start a second
poller or create a machine-learning estimator.

For each exact scope (domain, restaurant, Moscow date/hour, time window, source
report definition, authorization/map version and observation generation), keep
distinct stages and use one explicit accounting unit:
- source control total / rows fetched and complete pagination;
- validated unique IDs and classified rejection counts (invalid, duplicate,
  mapping/ACL unavailable, ambiguous), with no IDs exposed in diagnostics;
- disjoint confirmed partitions (receipt count once per receipt; attendance
  employees once per point/date), residual unknown until independently resolved;
- saved generation / reported aggregate and timestamp of original observation.
Never subtract unrelated units (revenue vs receipts; attendance records vs
distinct staff). A repeated fetch or cache hit is not a new source watermark.
Require matching control totals and complete source evidence for a claim of
complete coverage. Missing source or unknown partition is not zero. Positive
partial items remain separately identifiable; do not certify a complete total
or allocate the residual proportionally.

`utils/iiko_data_quality.py` provides a pure comparison of same-unit control and
reported counts. It makes no claim about scope/authorization, disjointness, or
freshness. In roster Sync Core exact-ticket source evidence now prevents a
contradictory empty projection from replacing a prior good snapshot or being
served as verified empty. The explicit two-day coverage report labels the count
gap between the validated distinct staff from iiko and the saved projection.
Its scope is already filtered by approved mapping and eligibility; even a
reconciled projection does not prove all staff or all raw iiko records were
requested. No additional queries, new retention, provider limits or data access.

Next (separate candidates): reconcile each Sales receipt/hour with its identical
control window; do not let an uncertain hour invalidate unrelated confirmed
hours, while only complete days claim exact full-channel totals. Reconcile
historical day/point coverage before serving a range; expose no-data/partial
rather than inventing zero; bounded backfill under existing allowance. Keep
last independently validated snapshot, don't refresh its observation time on a
failed/incomplete fetch. Track aggregate rejected-stage reasons, stale age,
operation start wait, provider latency, processing latency, exact cache hit,
and queue backlog across replicas. Targets on the test stand: 100% conservation
of known unique units; no false zero; no count inferred on incomplete scope;
no extra iiko requests per render; measure p95 cached entry on physical devices,
and measure coverage by source generation rather than promising provider
freshness faster than the existing global/per-point gates permit.
