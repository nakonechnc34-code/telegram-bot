# Central iiko stop-list consumer handoff (OFF)

Based on #940 exact 84067ca56c135da233629f075edf22d6c6b1d5f5. Preserve
existing persisted plan, independent recipient authorization, durable worker epoch,
poll claims, state/outbox transaction, receipt and uncertain no-replay. Keep
#862 production-scoped plan store and its protections unchanged. This branch
only separates the data-only Batch type from the old credential-owning
collector; the mock PG pipeline reads a normalized central candidate.
No source/Telegram calls, production grants, DDL, startup or deployment.

## Verified provider contract (official guides reviewed 2027-01-01)

- [Authorization](https://api.iiko.help/docs/concepts/authorization/):
  v2 authentication uses the existing application triplet; the legacy
  field apiLogin and v2 apiKey are the same organization key name concept.
  No separate authentication in the StopLists consumer. #940's old
  cloud acquire (including v2/shared-key mode) remains a disconnected legacy
  rehearsal, **not** to be started alongside the central producer.
- [Stop lists](https://api.iiko.help/docs/en/guides/stop-lists/):
  POST /api/v2/access_token obtains the common Cloud token.
  POST /api/1/organizations and POST /api/1/terminal_groups discover
  independent Cloud IDs. POST /api/1/stop_lists reads group availability;
  organizationIds required, terminalGroupsIds scoped, returnSize=true.
  Read works on all plans. Do not call mutation/check methods. Scope is not
  the Sales OLAP Department.Id nor a restaurant name.
- [Cloud connection diagnostics](https://api.iiko.help/docs/en/concepts/cloud-api-diagnostics/):
  POST /api/1/terminal_groups/is_alive is a connection signal, not stop-list
  freshness proof. Request uses terminalGroupIds (not terminalGroupsIds).
- [Rate groups](https://api.iiko.help/docs/concepts/rate-limits/) apply to
  the API key across apps/orgs. The existing adapter maps organization/group
  discovery to dictionaries, is_alive to pos_availability, stop_lists to
  stoplists; reading is explicitly Data: stoplists, read access and
  bucket identity must be pinned in central policy. Numeric quotas are not
  published by iiko; do not infer them from success. Current common-core
  operator caps 2s per account / 600s per bucket / 60s lease / ledger cap
  1000 remain stricter than a desired 5-minute poll. Never bypass these,
  split credentials to evade quotas, or retry 400/401/403. A 429 extends
  global/group hold according to core policy; uncertain attempts stay held.
- [Webhooks](https://api.iiko.help/docs/guides/webhooks/):
  StopListUpdate is a change signal, not item data; future centrally
  authenticated ingress can coalesce/deduplicate wakeups by scoped group,
  schedule exactly one admitted read when due. It cannot itself prove the
  actual list and must not directly trigger Telegram. Webhook delivery,
  signed/authenticated ingress and any platform event metadata remain OFF.

## Production integration sequence (not authorized by this branch)

1. Core alone owns existing AUTH, token cache and account/revision admission.
   Do not add a credential copy or new per-module token, HTTP client, scheduler,
   networking or provider access to the StopLists service. Reuse central
   dictionary cache and serial permits. Never attach a second legacy gate
   against the same key. Extend existing ledger with explicit reviewed
   method/bucket contract, same account/key authority, same durable fencing,
   then separately qualify actual allowed scopes.
2. Independently validate canonical WOKKER restaurant key ↔ Cloud organization
   UUID ↔ terminal group UUID mapping, all actual groups visible/approved.
   Keep the Sales Department namespace separate even if values happen to agree.
   No lookup by name; shared org across points needs explicit group-level
   mapping proof and a separate change, current candidate fails closed.
3. Core publishes an immutable normalized stop-list candidate and its
   provenance from a committed permit/reply on a dedicated least-privilege
   read model. Pin account, exact grant/revision, method, correlation id,
   observed time, group coverage and integrity in the stored record. No
   provider credential/token/payload or production account is consumed here.
   Host must verify writer/reader grants, immutable provenance and revocation
   inside publication; pure shape validation is not authentication.
4. Existing #940 worker runs on its own fenced epoch and durable local polling
   claims; it reads latest core candidate only. No extra provider polling per
   route or restaurant. New central_candidate helper returns only
   freshness_unverified, never creates independent source freshness proof.
   Missing, stale, malformed, not-alive or unproven groups stay unknown;
   no false clear/removal, no broad report. Independent source verifier,
   dictionary product/size IDs, group coverage and role checks must precede
   actual publication.
5. The existing atomic event+summary reservations and no-replay behavior
   remain; multi-terminal restaurant transitions conservatively HOLD.
   Actual scoped outbox/receipt, recipient verification, and operator
   activation must be proved separately. No production sending or source
   activation here.

Tests: mock broker produces one candidate for 18 synthetic restaurants;
transport-free handoff rejects mapping/scope/time drift, duplicate groups,
mis-scoped group and shared restaurant ambiguity; candidate count/freshness
remain distinct. Existing persisted worker and multi-route PG17 fixture
exercise baseline, idempotent restart, atomic event/summary reservation,
multi-terminal no false remove, recipient revocation, uncertain no replay.
These tests do not establish live iiko rights, provider freshness, physical
VPS ledger compatibility or actual Telegram delivery.
