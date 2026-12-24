# Yandex visible UI collection: two independent source transports

This draft owns the pure orchestration contract and a synthetic test suite,
not an actual provider automation, production health gateway, or release.
No source login, real source scraping, data capture, submission or sending
is performed. Existing #577 privacy, owner scope, baseline, source proof
generation, Telegram bindings, stale checks and dedupe stay authoritative.

## Target operational design

One independent, bounded monitor per source, nominally every 5 minutes
(288 observations/day/source only if provider explicitly permits this mode).
No overlapping passes; finish within slot or retain last valid snapshot.
One ordinary authorized browser profile managed by owner/browser platform;
no exported/imported cookies, captured passwords, tokens or localStorage,
no headless evasion, hidden API, CAPTCHA bypass, paywall bypass or retries
after activity block. Use a distinct authorized profile for each source if
possible; source session never goes to Amvera. Reauthentication is performed
by owner through normal interface. The monitor consumes only rendered
visible data, exact source-specific restaurant mappings, date and rate,
a safe category, and stable identity proof. No screenshots/raw guest names,
full free text, images, health/phone/email/address data or raw source IDs
in server storage or logs. Stable HMAC key in approved local secret storage;
source credentials are separate from #577 write-only WOKKER scope.

Maps: use only exact owner-mapped card and publicly displayed Share review
link. Parser already validated two public examples for one card; each
point must independently establish coverage, visible date and all ratings,
sort new first and traverse until rolling window end, verify independent
count and no cap. Public individual ID != author ID. On incomplete
pagination/card mismatch, no submission; no inferred empty/zero.
Use #577 `visible_maps_payload`, then exact scoped authenticated ingestion,
server proof generation and approved target. First full snapshot after
activation/re-arm is silent. New stable IDs only, edits and deletes do not
make new reviews, repeated same source ID cannot resend; ambiguous
provider-send acknowledgement never retried. Server's durable state,
not local in-memory cache, establishes restarts and baseline. Actual
Maps reviewer identity proof on all 15, owner scope and authorization
are unverified. Provider documents a supported email notification path;
prefer it if exact actual event and entitlement verified.

Vendor: ordinary authorized source UI, `Отзывы → На рестораны → Еда`,
all ratings/comments/statuses, exact all 15 restaurants and completed
visible window; no guessing timestamps or converting order IDs into
feedback IDs. Official documentation says latest 200 comments, which
is not the same as all ratings. Exactly 200 or incomplete means cap
may hide qualifying entries: no complete snapshot or Telegram trigger.
The prototype returns only HMAC order-association evidence (no raw
number), never submits to review queue. Duplicate observed order within
window, courier/dish feedback, unknown point or malformed label all
fail closed. Do not equate missing comment with missing rating.
Separate genuine order feedback event would need provider-confirmed
one-to-one semantics, stable unique identifier, coverage assumptions
and explicit WOKKER product decision; current visible evidence does
not justify such semantics. Official `POST /v1/feedback` uses separate
feedback.id but is explicitly subscription-only. Do not obtain that
endpoint by bypass. Confirm with partner support whether free five-minute
rendered polling for internal restaurant-quality use is allowed and exact
limits, and whether a free stable feedback event/source exists.
Vendor ratings and per-date counts are independent from alerts and
may only submit verified exact UI values; official filtered feedback
statistics are subscription-only, so all-day/all-rating completeness
cannot be claimed from free comments list.

## Health / failure handling

Source state enumerations: stopped, source_unverified,
source_activity_blocked, source_timeout, incomplete, re_auth_required,
baseline_required, ready. Report state-only transition to a future
health gateway. Never emit raw error, credential, source data or
guest fields. Health gateway must durably persist last notified state
per source/owner/destination, verify explicit health-alert opt-in and
current private confirmed Admin topic, then atomically claim precisely
one notification per transition (no poll-by-poll spam, no uncertain
delivery retry). Ordinary restart must preserve transition history.
This draft's callback demonstrates only the local transition behavior;
durable state/target binding and actual delivery are NOT implemented
or tested here. A missing/failed health gateway never resumes source
alerts or affects last good snapshot. Keep the existing review source
gate OFF until actual source permission and completeness verified.
On blocked/reauth, stop source ingestion/dispatch immediately; owner
recovery must revoke/re-arm source proof generation, fresh full
silent baseline; ordinary app restart with unchanged proof generation
does not require resubscription. If collector slot/coverage fails,
report status and preserve last good snapshot; expiry and proof gates
prevent stale dispatch. No retry through another identity or proxy.
Delayed visibility, edits, deletion and moderation can mean no event
was captured; this is not a guaranteed 5-minute guest-to-Telegram SLA.

## First real preflight (no production writes or messages)

1. Owner/partner confirms source automation terms and actual WOKKER
   role, maps exact active restaurant manifest (15 verified candidates,
   exact current keys to be resolved by owner). Ordinary authorized
   browser session visible; no extracted credentials. A denied access
   operation, CAPTCHA, paywall or activity rate limit halts.
2. Operator reads rendered all-source window, records only sanitized
   completeness evidence, date, rating distribution, salted HMAC
   identities if genuine. Compare a second permitted observation
   after 5 minutes, do not submit/schedule or send. Validate per-point
   count, exact provider identity and stable repeat/change. If no
   genuine natural new review occurs, do not synthesize production
   event; synthetic fixture tests remain separate.
3. Require explicit proof of automation entitlement, stable feedback
   identity/coverage, secure session storage in approved browser
   environment and durable health gateway before any scheduled collector
   is commissioned. Confirm owner database scope/target via existing
   #577 proofs and separate release approval.

## Official sources

- Vendor partner offer: https://yandex.ru/legal/oferta_eda/ru/
  (web program and API are distinct, credential confidentiality and
  partner responsibilities; no clear specific grant for automated
  five-minute visible feedback collection found).
- Vendor reviews/last 200 comments: https://yandex.com/support/eda-vendor-ru/ru/rating/rating-up
- Vendor webhook, subscription only: https://yandex.ru/dev/eda-vendor/doc/ru/ref/Otzyvy/partner.feedback.post
- Official support: https://yandex.com/support/eda-vendor-ru/ru/help/support
- Yandex Business reviews: https://www.yandex.ru/support/business-priority/ru/reviews/reviews
  (owner/representative network cabinet, last 600 published reviews,
  no bare rating counts, possible moderation/synchronization lag).
- Email notifications path: https://yandex.ru/sprav/notifications
  (actual account entitlement/payload not yet verified).
- Terms: https://yandex.ru/legal/rules/ru/ §§5.2.10,6.2;
  https://yandex.ru/legal/maps_termsofuse/ru/;
  https://yandex.ru/legal/clients_termsofuse/ru/.
