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
