# Automatic Yandex review alerts (dependent #576, OFF)

This is **delivery only**, not a source monitor. No live data or actual
Telegram send during isolated tests. Does not change Sales or rating workers,
their topic schedules, app permissions, rating digest, or existing manual
review delivery. Existing source baseline and target configuration preserved.

1. Complete #575 and #576 isolated validation + manual schema/least privilege,
   current owner and exact active point mapping, and independent permitted
   real-source demonstration. Apply `docs/sql/wokker-yandex-alert-worker.sql`
   manually with approval after all preceding schemas; no startup DDL.
2. Confirm target is exact private forum topic, recipient audience, current
   owner, source toggles, separate owner proof/test receipt; no topic reuse with
   Sales/reminders/ratings. Real source stable IDs and full coverage still must
   be proved, not inferred from fixtures. First complete baseline is silent.
3. Keep `WOKKER_VENDOR_REVIEW_WORKER` OFF by default. Only after explicit
   approval set it together with existing collector and review send flags.
   Worker does not start if any required flag missing. Source collector must
   submit a genuinely fresh validated snapshot **after** worker flag enabled.
   An exact replay, manual snapshot or proof from earlier configuration does
   not activate delivery. Current collector proof is recorded atomically with
   accepted snapshot; receipt/credential, mapping and binding revisions, epoch
   and exact source observation must match. Revoked/expired credential,
   disabled source, owner revocation or changed target blocks auto-send.
4. Only candidate rows already pending in existing current epoch can be
   claimed. Dates before source activation date, observations before enable or
   baseline, stale >24h and stale source snapshot >10min are blocked. Since
   upstream visible dates may have no publication time, a review is known new
   to the complete baseline, not claimed created at an invented time. Dates
   not proven or IDs unverified cannot enter a trusted collector payload.
5. Shared advisory locks with existing modules, bounded one claim per cycle
   and existing global 10 attempts/hour. Oldest eligible across Vendor and
   Maps; claim committed before provider call. Recheck owner, flags, source,
   bound target and credentials immediately before provider call. Exact
   private forum group (no public username), existing verified bot and
   topic send acknowledgement. No guessed target or automatic broad audience.
6. No retries for attempted, sent or unconfirmed. Crash after claim/before
   send may omit alert; crash after send cannot replay. Failed/uncertain
   provider response marked unconfirmed, never automatic retry. Exact source
   changes between claim/send suppress instead of sending stale data. Rejected
   pending rows and finished outcomes discard transient order number.
7. App worker polls only its local DB every five seconds when flags enabled;
   provider call only when actual queued validated candidate. No request-time
   network, no source scraping, no extra Sales traffic. Exceptions log only
   generic unavailable, longer backoff. On suspicious behavior disable worker
   and source flags; revoke collector secret and review status. Do not recover
   old pending or unconfirmed by manually re-enabling blindly.
8. First genuine real guest review after complete baseline may be verified in
   the authorized private topic; do not generate fake reviews. Before that,
   this is a release candidate, not operational monitoring.

Tests: isolated PostgreSQL + dummy Telegram transport. Concurrent claims,
restart after durable claim, history/baseline, two sources, revocation,
owner/source/target changes, manual snapshot invalidating proof, private target,
uncertain send/no duplicate. No provider credentials or real communication.

Source evidence gates `WOKKER_VENDOR_REVIEW_IDS_VERIFIED` and
`WOKKER_MAPS_REVIEW_SHARE_VERIFIED` are independent and OFF by default.
They also gate manual alert activation/ingest/dispatch/final send, while
allowing disabling and preserving independent ratings/count-only digest.
Current Maps evidence: two observed individual Share IDs on one confirmed
card; all 15 still require real verification. Vendor review ID not confirmed,
so Vendor alerts blocked. Revoking source evidence flag prevents queued
automatic and manual attempts; no historical recovery.

Mandatory persisted proof generation and re-arm: boot compares current
source/owner generation with private observed state. Same generation and
owner preserve epoch/baseline/fresh eligible pending across ordinary restart.
Observed OFF/ON, generation change, owner config/role revocation atomically
invalidate proof and suppress pending, even when next request is rejected.
Explicit owner re-arm creates silent new source epoch; changed generation
also requires new scoped credential. No automatic re-arm or historic
delivery. Rotate generation for every reactivation if an OFF transition
could have gone unobserved, coordinate replicas. Stale snapshots must be
refreshed; attempted/unconfirmed never retry. See collector docs.
