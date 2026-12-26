# Vendor — автоматическая подготовка наблюдений из periodic mTLS (OFF)

Этот release развивает #652: разрешённый source reader на VPS, automatic
staging, реальное автоматическое принятие **наблюдений заказов** в
существующий WOKKER feed/queue, exact receipt. Это не autonomous review
dispatch. Номер заказа + ресторан не является доказанным стабильным
feedback ID; «Сегодня/Вчера» не доказательство момента публикации.
До получения разрешения поставщика на periodic visible access не
запускать reader или auto intake; не обходить CAPTCHA/login/paywall.

## Separate activation, existing #651 routes

1. Deploy exact release OFF first. Separately approve
   `docs/sql/wokker-vendor-periodic-intake.sql`: one new restricted
   receipt table; no changes to existing observation feed/seen, #651
   bindings/route table, #652 health tables or ratings. Fresh deployment
   requires separate database backup/restore and PG17/ACL checks. No
   automatic startup DDL. Receipt immutable wire SHA, source pins, owner,
   route HMAC, observed/prepare time, count, kind. Only state and ACK
   timestamp updatable by runtime; no raw orders, comments, Telegram IDs,
   deletion or reset. Migration rollback is transactional; after actual
   receipts preserve them, disable feature instead of dropping.
2. Source and transport separately confirmed, #652 reader and mTLS
   listener actually authorized/running, current exact source pins,
   accepted initial silent baseline through #649, active second territory
   #651 and both groups verified. Their frozen active restaurant sets
   must be disjoint **and cover the exact entire active registry**. Missing
   restaurant, membership drift, pin/owner change fail closed; no broad
   fallback. Existing role permissions remain unchanged.
3. Explicit opt-in on WOKKER (only after separate authorization):
   `WOKKER_VENDOR_PERIODIC_AUTO_PREPARE=1`,
   `WOKKER_VENDOR_PERIODIC_AUTO_PREPARE_SOURCE_ALLOWED=1`,
   `WOKKER_VENDOR_PERIODIC_AUTO_PREPARE_OWNER_ID=<exact configured owner>`,
   `WOKKER_VENDOR_PERIODIC_AUTO_PREPARE_BINDING=<exact primary revision>`.
   Existing `WOKKER_VENDOR_PERIODIC_TRANSPORT_ALLOWED=1`, periodic PKI,
   token/source permission and #649 REVIEW_ENABLED/CURRENT_ALLOWED remain
   required; previous one-shot transport/probe disabled,
   `WOKKER_VENDOR_OBSERVATION_SEND=0`.
   **`WOKKER_VENDOR_PERIODIC_AUTO_DISPATCH` must stay OFF**.
   If set, worker refuses intake with identity/comment contract blocker.
   No fabricated operator session or comment attestation is used.

## Actual automatic flow

- Background poll every 300s only to the protected VPS mTLS listener, not
  the third-party source. If reader is mid-check, recheck our own staging
  endpoint after 30s; no extra Vendor request. Validate fresh heartbeat,
  fixed TLS/host/pins and immutable full snapshot under existing locks.
- First basis must previously have been accepted manually. On same day
  new monotonic snapshot, complete scope, no new ambiguity (changed or
  missing observations), no pending or uncertain claim in either queue:
  prepare automatically in existing #649/#651 transaction. New eligible
  current-day unseen order observations only; global hash and immutable
  per-claim destination used unchanged. Previous day or ineligible
  observations are silent baseline. The exact wire receipt is inserted
  in that *same* DB transaction. No send and no ACK while pending or
  uncertain exists. Never recreate history or override an existing claim.
- A quiet day transition may auto-baseline only if **zero unseen eligible
  current-day order observations** and no changed or unresolved rows.
  If newly visible eligible orders appear at rollover, stop and show
  that owner review is needed; do not silently discard or send them.
  Old-day missing history is not automatically backfilled.
- VPS reader may stage a newer snapshot while the old exact lease is
  held. Intake is blocked until pending is resolved; no feed replacement
  or suppression. #649 owner uses the existing exact order/point/rating/
  day and individually confirmed visible comment/absence; if lease
  expires, a fresh full exact matching snapshot can prove it. Owner
  must still send only after actual comment attestation. Never use
  metadata-only comment state as guest text/absence proof.
- After drain, auto worker revalidates exact durable receipt, current
  owner/pins/frozen route, same fresh feed and zero pending/uncertain.
  ACK exact digest, source idempotent marker; only confirmed peer ACK
  updates WOKKER receipt. Lost response: retry the exact own receipt even
  if peer returns empty or newer staged snapshot. Empty never proves an
  ACK. Old uncertain ACK replaced by a newly accepted snapshot remains
  `superseded_unconfirmed`, not falsely acknowledged. ACK is transfer
  receipt only, not Telegram delivery. A manually accepted snapshot with
  no auto receipt is not silently claimed/ACKed by this worker.
- Admin → Отзывы и жалобы → Автоматический приём снимков Vendor shows
  pending/uncertain, last preparation / confirmed transfer, blockers and current-process last attempt/result (if process restarts this transient field is unknown; durable receipt times remain).
  No external send, no DB writes in that status request. #652 heartbeat
  remains independent. To stop auto intake, turn its flag OFF; leave
  receipts and pending history unchanged.

## Remaining production evidence

Verified provider permission for unattended UI, actual recurring source
read and persistent mTLS, valid complete territory registry, exact
stable feedback identity and visible complete comment contract are not
established by isolated tests. For future dispatch use a genuine
authorized source event contract that proves stable feedback identity
and each review's exact text or explicitly proven absence, binds it to
current route/claim, and implements durable provider outcome handling.
The current observation envelope does not carry this proof. No automatic
review dispatch adapter or bypass is present. First actual new review
should be verified in Vendor and received via the existing #649 path;
never count synthetic fixtures as production success.
