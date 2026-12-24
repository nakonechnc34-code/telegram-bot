# Yandex collector: scoped write-only ingestion (draft, OFF)

This candidate extends approved #575 without enabling any delivery, source
monitor or schema migration. No browser/login/cookies/hidden API/CAPTCHA
implementation; `utils.yandex_collector_contract.build_payload` is a
**synthetic-fixture normalization adapter**. It proves contract validation, not
that Yandex currently exposes stable review IDs, a permitted automated client,
or full result counts. Stop if those observations cannot be established.

## Operational prerequisites

1. Verify the official/authorized visible Vendor and Maps UI (all active points;
   current business count 15, dynamically checked at mint and ingestion). Confirm
   exact Vendor point addresses and Maps card IDs in owner rating mapping; Maps
   alerts additionally require the identical explicit card registry.
2. Proof of stable review ID from an actual visible review identifier or
   individually shareable review link; **not** profile ID, order number, guessed
   URL, author/name/text/rating composite. Adapter accepts only the confirmed
   opaque review ID (not the raw URL). If Vendor/Maps UI does not demonstrably
   provide it, stop. No secret/cookie extraction, paid API workaround, or
   automated CAPTCHA. Public Maps card rating does not prove individual review ID.
3. For each window traverse every visible page, verify end of list and independent
   point counts, date headings/exact publication date (not countdown or detection).
   A missing point, stale authorization, partial page or unknown coverage is not
   zero. For digest require explicit Yandex Eats service filter and 1–7 complete
   finished Moscow dates, all ratings including 4. For rating cards use displayed
   values and confirmed actual vendor forecast fields only, never infer from
   old rating; verified no rating is null, unverified is rejection.
4. Keep a stable random 32-byte HMAC key in collector-controlled approved secret
   storage, separate from API credentials; never in chat, logs, repo, browser
   page or server payload. No key regeneration per run. Loss of key requires
   pause, owner review and new silent baseline; do not silently create new IDs.
   Raw review IDs stay only in extraction process memory; all payloads are
   sanitized. Stable IDs and source completeness are independently verified
   upstream facts, not proven by a self-attestation flag.
5. Apply `docs/sql/wokker-yandex-collector.sql` *manually* only after #575 schemas
   and verified least-privilege role/backup. Private RLS and no PUBLIC privileges.
   No production schema/default DB role or connection change. Credential is an
   application write-only principal, never offered as a general DB login.
6. Set both existing owner flags/IDs to same current verified superadmin. Keep
   new `WOKKER_YANDEX_COLLECTOR_ENABLED` OFF until authorization and exact CI.
   Strict HTTPS + exact portal host. If Amvera terminates TLS before application,
   only explicitly verified literal ingress peer IPs in
   `WOKKER_COLLECTOR_TLS_PROXY_IPS` and a single exact HTTPS forwarded header
   are supported; arbitrary proxy headers/IP ranges are rejected. Verify
   production TLS topology independently; do not set a wildcard.
7. Owner desktop Admin → Яндекс → Отзывы и жалобы → Служебное подключение сбора.
   Explicit issue one credential for one scope, expiry 1–30 days. All current
   restaurant keys and mapping revision bound; alert credential also bound to
   current target revision. Issuance atomically revokes previous scope token.
   One-time secret appears only in owner no-store response; no retrieval/list,
   no chat/clipboard automation. Copy into approved collector secret storage via
   owner-controlled workflow. Browser tab hide/page leave clears displayed secret.
   Revoke/rotate anytime; owner role dismissal, mapping changes, restaurant
   membership change, target revision change, source disable all fail closed.
8. On each verified snapshot, use one POST on exact HTTPS portal. Header exactly
   `Authorization: WokkerCollector <credential-id>.<random-token>`.
   Neither cookies, browser Origin, query credentials nor legacy Bearer tokens
   are accepted. Ingest route `/api/internal/yandex-collect/<scope>`.
   Scopes: vendor_reviews, maps_reviews, vendor_digest, vendor_ratings, maps_ratings.
   The collector never reads employees, schedules, targets or settings, and
   never calls dispatch/send. All scopes use existing validated internal ingestion
   code within one transaction. Alert ingestion requires already-proven private
   target/test/enable and current source state. It queues, never sends.
9. Body is `{"coverage":[{"restaurant_key":"...","source_key":"...", "complete":true,
   "expected_count":...}], "snapshot":{...existing #575 shape...}}`.
   Coverage exact all active mapped points including confirmed zeros. Digest
   additional per-date coverage in snapshot. Credential never receives binding
   or target details; owner supplies manifest with one-time token. Server checks
   exact scope, mapping, coverage, count, dates and existing parser rules.
   Authentication digest is constant-time compared against stored digest,
   raw token never persisted. Replay of exact last accepted body acknowledges
   previous count without rewrite; older/different timestamps rejected by source
   ledger. 15-second attempt minimum, bounded JSON 500k, statement/lock timeouts.
   Rejected payload rolled back to savepoint, previous snapshot preserved.
   Audit minted/rotated/revoked/accepted/rejected with metadata/count only.
   Unknown invalid tokens are not recorded as raw identifiers or payloads.
   Return only accepted/count/replayed, or generic error; no target data.
10. No automatic alert sender is part of this candidate. After real authorized
    collector and explicit flags, a separate worker is needed for queued alerts.
    Initial full baseline never sends historic reviews; do not turn queued
    data into claims without target proof and release approval.

No production data, credentials, real provider calls, scope grants or actual
upstream collection in tests. Synthetic review IDs/ratings are only fixtures.

## Verified source preflight (additional independent gate)

Public Maps: observed in two distinct individual reviews at one confirmed
restaurant; same review produced identical public ID twice. This is observed UI
behavior, not official API specification. The visible share link is exactly
https://yandex.com/maps/org/<mapped-org-ID>/reviews?reviews[publicId]=<26 lowercase ASCII letters/digits>.
The publicId is not author/profile ID. Local `visible_maps_payload` accepts
only this host, exact mapped org and reviewed query, ignores allowlisted UTM
tracking. A visible Telegram share href may be parsed locally as data
(`https://t.me/share/url`, one nested URL), never followed or sent. No raw
URL or publicId in resulting payload, only keyed hash. Require visible share
proof for each reported review, complete per-card traversal/count and fresh
actual observation time; earliest of all 15 cards used (max 10 minutes,
same Moscow date). Unexpected formats, pagination or duplicate ID reject.
Still verify all 15 cards before actual alert enable.

Vendor: visible UI selection `service=eda` proves Yandex Eats filter; no
stable individual review ID is yet confirmed (order number is not a review
ID). **Vendor alerts remain OFF.** Independent
`WOKKER_VENDOR_REVIEW_IDS_VERIFIED=1` or
`WOKKER_MAPS_REVIEW_SHARE_VERIFIED=1` required for corresponding alert
activation, owner-manual or service ingestion, dispatch, final delivery,
credential mint and auto-worker, default OFF, only operator after proof.
Owner can always deselect/disable even if target collision or evidence gate is
OFF; existing rows are not fabricated or retroactively sent.
Ratings and count-only digest do not require individual IDs and do not
depend on these flags.

Count-only digest: `visible_vendor_count_payload` accepts confirmed independent
visible total and each of the five explicit rating counts per point/day, complete
all active point/day coverage and exact service filter `eda`, date range and
fresh point observation timestamp. Output snapshot omits reviews; coverage rows
contain `ratings` (keys 1..5), `count_observed:true`.
Server validates all five non-negative integer counts sum to independent
expected_count, every point/day exists, aggregate scope totals match, all ≤ limits.
A missing rating/count/date/point is rejection, not zero. No synthetic review
IDs, no alert queue writes. Old row-ID contract remains backwards-compatible.

Operational cadence: source collection sequential and compliant, no hidden
API or burst. Start with one proof cycle per source, then review poll no more
often than configured 15/30/60 minutes, back off on blocked/partial/stale UI.
If 15-point cycle cannot complete within 10 minutes using earliest timestamp,
reject the whole snapshot; do not make timestamp artificially newer. Ratings
and daily digest can collect near scheduled slot independently (only complete
applicable range); no zero fill, no guessed forecast. These parsers do not
execute or promise a live source monitor. Actual automation, secure local
stable HMAC storage, source account/terms, private target, DB role and baseline
are operational prerequisites.

## Mandatory explicit re-arm proof

Both source verification flags require an independently issued canonical UUID
generation in `WOKKER_VENDOR_REVIEW_PROOF_GENERATION` or
`WOKKER_MAPS_REVIEW_PROOF_GENERATION`. Boolean 1 alone is OFF in effect.
Generation binds source status and review-scoped credential. Apply
`docs/sql/wokker-yandex-review-rearm.sql` manually for existing #575 schema;
fresh schema includes the nullable proof field. Existing source rows/seen
history are retained; NULL/mismatching proof cannot send.

After verification/change or process restart, owner explicitly activates or
uses “Пересоздать базу без старых уведомлений” for each selected source.
This suppresses pending rows, clears transient order numbers, creates new
source epoch/cutoff and a new silent first complete baseline. Source activation
time must be after current process boot and every locally observed proof flag/
generation transition. Merely flipping a gate back ON (same generation) after
a restart or observed OFF does not re-arm; changed generation also invalidates
old collector credential. Owner must issue a new credential for changed generation.
No historical replay, no delete. Manual settings read and disable remain allowed
when evidence missing or topic collision.

Process restart is intentionally fail-closed even for unchanged proof: re-arm
requires explicit owner action, not startup writes. Verify synchronized DB/app
clocks and a single coordinated deployment/runtime; if multiple replicas exist,
re-arm after all relevant workers boot with same verified generation and retire
old configuration. New/older-process divergence cannot be assumed safe. An
unobserved in-process environment mutation OFF then ON between all checks is
indistinguishable from unchanged config; do not mutate server environment inside
a running process, use coordinated restart and re-arm. Until that topology
is proven, actual activation is blocked.
