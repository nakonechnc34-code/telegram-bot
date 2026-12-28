# Совместный кандидат Яндекс: отзывы, рейтинги, сводки

Объединены №569, №571, №573 (мгновенные отзывы и отдельный агрегат Vendor) и №572, №574 (утверждённая карточка рейтингов v5, расписания территорий). Старая singleton-схема рейтингов №572 отдельно не выпускается и не устанавливается. Функции независимы, приватная тема может совпадать у одного владельца, нет отправки по умолчанию. Все изменения production требуют явного согласования.

## Порядок операторской подготовки
1. Подтвердить точное окружение, least-privilege runtime и резервную копию с проверенным восстановлением на изолированной копии. Не выдавать BYPASSRLS, не менять общую роль/DATABASE_URL для обхода. Убедиться, что ни одна экспериментальная схема не установлена в рабочей БД; при наличии — остановиться и согласовать миграцию.
2. Для свежего экземпляра вручную применить строго по порядку docs/sql/wokker-vendor-reviews.sql (уже source-aware, НЕ применять дополнительно sources-migration), docs/sql/wokker-review-daily-digest.sql, docs/sql/wokker-yandex-ratings.sql (multi-schedule). Проверить RLS, отсутствие PUBLIC grants, точные права runtime. Для предотвращения совпадающих тем обоим модулям нужна узкая возможность чтения другого binding; для read-only карточки жалоб планировщику рейтингов — исключительно SELECT daily_snapshot/daily_counts. Никаких глобальных полномочий.
3. Только после проверки exact CI и разрешения администратора установить owner-only ADMIN и OWNER_ID переменные обоих модулей (один и тот же подтверждённый действующий суперадмин). Все SEND/WORKER/TEST/AGGREGATE/OVERVIEW остаются OFF. Открыть единый раздел «Яндекс» и убедиться, что остальные роли не видят ссылки и не могут вызвать API.
4. Подтвердить точный список действующих ресторанов, их публичные карточки Яндекс.Карт и видимые точки Vendor. Не угадывать соответствия, не расширять охват из-за закрытия/временной остановки доставки. Выбрать Telegram-темы отзывов и рейтингов (допускается одна общая у того же владельца), убедиться в приватной аудитории, разрешить ровно одно обезличенное тестовое сообщение по явному действию для каждой новой точки назначения. Не делать getUpdates/менять webhook/настройки Sales.
5. Нужен отдельный проверенный разрешённый сборщик: обычный видимый Vendor UI (включая все 15 ресторанов после «Показать все»), публичные карточки Карт. При блокировке, истекшей авторизации, CAPTCHA или неполной выборке остановиться и запросить доступ; не обходить подписку и ограничения. Собирать только необходимые бизнес-поля; без guest identity, телефонов, cookies и скрытых API. Передача в систему только авторизованным узким контрактом. Служебное write-only удостоверение и автоотправщик подготовлены в отдельных выключенных модулях; реальный разрешённый сборщик/стойкие ID и доставка ещё не подтверждены. Нельзя заявлять, что автоисточник активен. Работа приложения не зависит от сетевых запросов сборщика; отдельный фоновый процесс.
6. Мгновенные отзывы — source-specific полная baseline без рассылки старого, затем только новые стабильные ID. Сводка рейтингов — точное расписание территории/темы/дней/времени, по умолчанию редактор предлагает 10:00 МСК, но настройки не сохраняются и не включаются автоматически. Дополнительный агрегат только Vendor, 1–3/5 и выбранный период завершённых дней; для каждого расписания свой scope. Сначала проверить актуальные снимки/превью и повторяемость на изолированном тесте. Затем, только по отдельному согласованию, можно включать источники/worker и выбранные расписания. Никогда не создавать тестовые отзывы для проверки. Первая реальная доставка подтверждается естественным новым отзывом или очередным реальным due-slot.
7. Для дополнительного агрегата требуются одновременно WOKKER_VENDOR_REVIEW_ADMIN=1, WOKKER_VENDOR_REVIEW_AGGREGATE=1, WOKKER_YANDEX_OVERVIEW_ENABLE=1 и совпадающие owner IDs. Привязанная область рейтингов передаётся в read-only агрегатор. Получение отзывов не должно ждать daily slots; ежедневные две карточки независимо фиксируют claimed/attempted/sent/unconfirmed. При сбое не перезапускать неопределённую отправку; остановить флаг и проверить фактическую тему.
8. Проверки после deploy: exact SHA и health, owner UI, отказ остальных ролей, оба модуля OFF до настройки, изолированный backup restore, затем отдельная проверка private Telegram target/bootstrap. Без upstream live-source данных и подтверждённого topic delivery считать функциональность кандидатом, не полностью запущенной системой.

## Известные ограничения
Не подключён реальный разрешённый мониторинг источников; служебное удостоверение, preflight и worker реализованы, но не были включены и реально не проверялись с источником/Telegram. Нет автоматического восстановления старых дат после полуночи; отображается пропуск предыдущего применимого дня. Если после claim приложение остановилось до upload, допускается пропуск, но не дубль. Не использовать гигантские backfill. Известная уязвимость Pillow остаётся отдельным блокером проверки, не отключать аудит.

## Дополнительный единый кандидат collector + worker + обязательный re-arm (OFF)
После проверки #575-схем и действительного least-privilege оператора:
`docs/sql/wokker-yandex-collector.sql`, `docs/sql/wokker-yandex-review-rearm.sql`
(для существующей #575, свежая схема уже содержит поле), затем
`docs/sql/wokker-yandex-alert-worker.sql` — только ручная изолированная
проверка и отдельное согласование рабочей БД. Не запускать DDL на старте.
Флаги collector/worker и обе source evidence verification + UUID generation
выключены по умолчанию. Boolean flip не re-arm; explicit owner source
activation/re-arm требуется после observed gate/generation/owner transition,
создаёт новую silent baseline/epoch, старые pending подавляются. Обычный
перезапуск с неизменной generation/owner сохраняет baseline и свежие
допустимые pending; attempted/unconfirmed не повторяются. Проверить deployment
topology, clocks, stable IDs, actual authorized UI collection and exact
private topic before activation. Vendor alerts remain blocked (review ID not
verified); Maps individual Share shape observed only on one card, validate
all restaurants. Ratings and complete count-only Eats digest independent.
Details: docs/wokker-yandex-collector.md and docs/wokker-yandex-alert-worker.md.

### Explicit Vendor-only rating schedule (default OFF)
Set `WOKKER_YANDEX_RATINGS_VENDOR_ONLY_SCHEDULE_ID` to the canonical UUID of the one existing intended territorial schedule only after owner verifies scope and enables the configuration. Unset retains the existing two-source behavior. A malformed ID fails closed, an all-network target is rejected, and other schedules are unchanged. The ordinary card and selected preview query only Vendor snapshots for the target; old combined corrections are not authorized by this switch. No new DB table, provider access, schedule mutation or automatic send flag. The 15:30 Monday overview still needs the exact same-day snapshot for Fri–Sun (25–27 December in the approved case) covering every active mapped point and closed day, with observed zeros and complete uncapped ratings counts. The rating card requires independent same-day Vendor data (maximum 90 minutes old) and a provider-visible forecast, not an arithmetic estimate. Verify actual all-service selection, active scope, counts and forecasts; the synthetic `visible_vendor_rating_payload` experiment (#647) is not proof of a deployed source reader. The selected schedule requires six confirmed forecasts even after the ordinary grace period. No live capture, new Maps permission or external send is authorized by this release.

#### Monday 28 Dec 2026 15:30 MSK: operator acceptance (no source automation)

1. Confirm the existing tested owner schedule UUID and unchanged private Telegram topic; exact active network is 14 and territory keys `cdm`, `erevan_plaza`, `kuzminki_mall`, `moskva_city`, `okeaniya`, `shchelkovskaya`; the other eight remain collection-only for this report. Schedule `[0,2,4]`, time `15:30`, overview enabled, periods `{"0":[3,1],"2":[2,1],"4":[2,1]}`. Do not edit the schedule or mapping to make it match without separate authorization. The selected-schedule readiness label reports contract, service choice, exact period, complete aggregate, rating/forecast counts and full network snapshot. Missing/changed scope stops selected scheduled generation. Other schedules retain their existing contract.
2. Before capture, verify authorized owner-visible Vendor report data; use the actual **review date** semantics from a permitted source, not rolling display group or order-number prefix. If the date is ambiguous, do not claim a closed day. No automated source reader is added in this release. For Monday 25–27 Dec, capture 14 active points × 3 complete closed days under `Все сервисы` with both `Еда` and `Деливери`; explicitly count each of ranks 1–5, including observed zero. A 200-row cap, missing point/day, duplicate cell, unknown date or unsupported filter means incomplete; do not submit that source. Confirm per-cell counts and total; do not derive count history from alert baseline/claims. Existing `/api/admin/vendor-reviews/aggregate` owner session, `WOKKER_VENDOR_REVIEW_AGGREGATE=1` and `WOKKER_VENDOR_ALL_SERVICE_DIGEST=1`, takes `{ "snapshot": {"service":"vendor_all","service_scope_version":2,"visible_service_filter":"Все сервисы","visible_service_options":["Еда","Деливери"],"service_filter_confirmed":true,"complete":true,"all_ratings":true,"expected_count":<sum>,"observed_at":"<actual ISO timestamp>","from_date":"2026-12-25","through_date":"2026-12-27","coverage":[{"restaurant_key":"<mapped key>","source_date":"2026-12-25","complete":true,"count_observed":true,"expected_count":<sum>,"ratings":{"1":<n>,"2":<n>,"3":<n>,"4":<n>,"5":<n>}}]}}`; repeat coverage row exactly 42 times for unique point/day. Submit within 10 minutes of actual observation on 28 Dec. No guest names, order numbers, comments or raw IDs are accepted; never fill missing cells with zero. Expect `accepted=true`, report_date 28 Dec, restaurant_days 42, actual total. The selected report rechecks the full 42-cell stored matrix, then renders just six scoped rows. If another territory cell is missing or capped, no overview PNG is dispatched, even if all six territory cells happen to exist.
3. Independently visit the permitted visible rating view/forecast for all 14 active points. Submit through `/admin-yandex-ratings` confirmed snapshot field (or the existing same-origin owner endpoint `/api/admin/yandex-ratings/snapshot`), exact mapping revision, `source:"vendor",complete:true,expected_count:14,observed_at:<actual ISO time>,rows:[...]`. Each row has exact approved restaurant_key/source_key and visible `rating` string. Include `number_of_five_star_reviews` (positive integer), `current_user_rating`, `next_user_rating`, `needed_confirmed:true` only when provider actually displays the forecast and those two ratings. Missing forecast fields remain absent, not zero or arithmetic estimate. Actual source timestamp within 10 minutes at receipt and maximum 90 minutes old at report. Choose 14:30–15:15 MSK for capture; capture date must be 28 Dec. If needed, use separate timestamps for the two independent captures. Never send or read Maps.
4. Open selected schedule and refresh: expected scope ready, both services ready, period 2026-12-25 — 2026-12-27, aggregate complete, network snapshot complete, ratings 6/6 and forecasts 6/6. Preview both existing PNGs (read-only, no Telegram); compare complaints (stars 1–3) and praise (5) with verified source counts, check exact six rows and no Maps column. The approved scheduled sender still claims each kind once and never retries uncertain delivery. Do not alter live flags, send a test or restart until separately authorized; missing forecasts block the selected rating preview and card even after 15 minutes. If no complete confirmed aggregate or no complete fresh rating snapshot, its own card stays blocked; the other card may be ready independently. If source permission or accurate dates/forecasts cannot be verified Monday, report the actual missing evidence, not a fully ready report.

#### Offline preflight candidate for the selected schedule (#647; no new source reader)

The existing protected order-observation stream is intentionally **not** an aggregate
source: order display groups are not confirmed historical review dates, and alert
claims/sent totals cannot supply a complete 14-point × 3-day matrix. Do not query
individual orders or alter the working reader. The count-only Eats adapter remains
separate and cannot be relabelled all-service.

The isolated `scripts/vendor_report_preflight.py` prepares one local snapshot
at a time for the owner UI (default) or the existing write-only collector envelope
(`--collector-envelope`, only if independently configured and authorized).
It does **not** collect the visible UI itself, upload data, run a schedule, accept
tokens, change flags or send Telegram messages. Both captures are independent: a
missing rating forecast blocks the rating file, not a separately valid count file.
Clock is taken at execution from the local timezone-aware system; do not change
it or replace old capture timestamps to simulate freshness. The selected Monday
digest period is necessarily 25–27 Dec **on 28 Dec**, not on the previous Sunday.
The 14 current exact mapping keys and six selected forecast keys must match the
server's selected schedule. Actual mapping values come from the owner-confirmed
Vendor address mapping; do not guess them. Never include personal/contact/order
data in these files.

Prepare an independently verified mapping JSON object `{restaurant_key: exact
vendor_source_address}` for all 14 active keys. In a separate capture file for
the digest, set the exact top-level fields:

- `source:"vendor", interface:"authorized_visible_ui", complete:true,
  service:"vendor_all", all_ratings:true, service_filter_confirmed:true,
  visible_service_filter:"Все сервисы", visible_service_options:["Еда","Деливери"]`;
- `observed_at`: actual timestamp when the complete capture was observed;
  `from_date:"2026-12-25", through_date:"2026-12-27"` for Monday 28 Dec;
- `points`: one entry per mapped active point, each exactly
  `restaurant_key,source_key,complete:true,days`; `days` contains one entry for
  each closed date, exactly `source_date,date_semantics:"review_date",
  complete:true,pagination_complete:true,count_observed:true,expected_count,
  ratings,observed_at`. Each timestamp is actual observation for **that** cell;
  all five keys of `ratings` (1,2,3,4,5) are non-negative integers and sum to an
  independently visible `expected_count` below 200. No unobserved zero, inferred
  review date, cap, duplicate, incomplete or stale cell. If these facts cannot be
  established in the authorized visible source, stop.

For the ratings capture use exactly:

- `source:"vendor",interface:"authorized_visible_ui",complete:true,observed_at,
  expected_count:14,visible_service_filter:"all",service_filter_confirmed:true,
  observed_services:["eda","delivery"],points`. Exact service assertions must
  be proved in the actual visible interface, not copied from the example;
- each point has `restaurant_key,source_key,complete:true,rating_observed_at,rating`.
  All 14 must have a visible valid rating. Only the six selected territory points
  additionally have `forecast_observed_at,current_user_rating,next_user_rating,
  number_of_five_star_reviews,needed_confirmed:true`; actual positive, integer
  service-displayed forecast and increasing provider rating, not an estimate.
  Do not collect forecasts for the remaining eight points.

Each capture preserves its own oldest evidence timestamp, which must be on the
same Moscow day and within 10 minutes of preflight and ingestion. Under separate
source authorization only, collect near 14:30–15:15 MSK Monday. Run, from the
repository root, on private locally stored observed data (new output path):

```bash
python scripts/vendor_report_preflight.py digest --mapping mapping.json --capture counts-capture.json --output counts-snapshot.json
python scripts/vendor_report_preflight.py ratings --mapping mapping.json --capture rating-capture.json --output ratings-snapshot.json
```

A successful digest reports 14 points; the emitted `coverage` has 42 cells.
A successful ratings capture reports 14 rows with only the exact six forecasts.
The files can be reviewed and copied into the existing authorized owner snapshot
fields described above. For an independently approved service collector the
`--collector-envelope` option emits its `coverage`/ `snapshot` shape instead;
no credential handling or POST is included. Check the real completeness again
before submission. Do not retry with loosened flags or fabricate evidence if
validation fails. A local fixture, successful preflight, or source-selection
assertion is not proof of actual Vendor permission or observed completeness.
No production action is authorized by this candidate.


#### Monday 28 Dec 2026 operator gate (before 15:30 MSK)

- Do not use the running review-alert reader, its rolling display group or its
  Telegram history as either report source. A source access grant for a prior day
  cannot establish Monday authorization. Confirm the provider-approved source
  method, scope, validity and permission to acquire and transfer only the
  aggregate/forecast information required for this report before accessing it.
- Identify the existing schedule from the authorized owner view by exact UUID,
  enabled status, confirmed destination, first territory (exact six keys),
  14 active mapped points, 15:30, Mon/Wed/Fri and period offsets 3/2/2 to 1.
  Confirm the actual mapping revision and that the source addresses are the
  owner-confirmed current ones, not inferred from restaurant names.
- The already-released selector is separate from this offline candidate:
  `WOKKER_YANDEX_RATINGS_VENDOR_ONLY_SCHEDULE_ID=<exact schedule UUID>`.
  For the selected schedule only it requires Vendor-only rendering (no Maps);
  without the selector, the existing dual-source schedule remains unchanged.
  Any setting change or disabling of an older dual-source schedule requires
  separate owner approval. Do not silently leave a Maps report scheduled when
  the owner requested no Maps. Check the existing owner/admin binding,
  `WOKKER_YANDEX_RATINGS_SEND`, `WOKKER_YANDEX_RATINGS_WORKER`,
  `WOKKER_YANDEX_OVERVIEW_ENABLE`, `WOKKER_VENDOR_REVIEW_AGGREGATE` and
  `WOKKER_VENDOR_ALL_SERVICE_DIGEST`; do not change unrelated schedules/flags.
- On Monday, use independent actual captures between 14:30 and 15:15 MSK
  only under that authorization: 42 independent all-service count cells
  (14 × Fri 25, Sat 26, Sun 27; all five actual integer counts per cell), then
  all 14 network ratings and the six provider-displayed forecasts. A true
  observed zero counts as data; an absent or capped cell does not. Do not
  assume the visible UI provides this matrix, exact review dates, or forecasts;
  if the approved source cannot establish every required fact, the respective
  card is blocked. Do not manufacture an interface field or timestamp to pass.
- Each independently prepared file must be ingested within ten minutes of its
  oldest actual evidence, on 28 Dec. If acquisition of all 42 cells cannot
  complete within that window, do not overwrite timestamps or submit an
  incomplete matrix. The rating snapshot must remain ≤90 minutes old at send.
  Review the two output files, submit via their authorized existing owner
  fields or separately authorized scoped collector, and verify accepted dates,
  cell count/total, and rating/forecast counts.
- Before due time, check the selected owner view: `scope_ready=true`,
  `service_ready=true`, `period=["2026-12-25","2026-12-27"]`,
  `aggregate_ready=true`, `network_points=14`, `territory_points=6`,
  `rating_snapshot_complete=true`, `ratings=6`, `forecasts=6`.
  Preview both cards without sending: confirm exactly six rows, no Maps,
  complaints 1–3, praise 5, and actual forecast from the provider. The existing
  scheduler handles the approved send, claims each report kind once, and does
  not retry uncertain outcomes. If a readiness field is false, report which
  source is missing; the two kinds remain independently gated, and never
  fabricate a result or manually replay a claimed report.


#### Compact operator worksheet: one local command per independent card

If the authorized visible interface actually offers a complete count matrix or
per-point/day cells and independently visible totals, copy the verified values
into a private UTF-8 TSV worksheet. If it does not, there is no supported
automatic report source in this candidate. This is a local input format,
**not** a claimed native Vendor export format or an automated browser selector.
No live endpoint, browser instrumentation or provider access is added.

Use the current owner-confirmed `mapping.json` (14 exact keys and source
addresses) and two separate TSV files. Header fields are exact, tab-separated,
in the order shown. Keep timestamps as text (actual ISO time with timezone);
do not use current time as a replacement. An actual batch-view observation may
share one timestamp across cells only when all were visible and verified at
that instant. Repeated source/service assertions must reflect the actual
scope used for each cell rather than being prefilled to make validation pass.

**Counts worksheet** `counts.tsv`, exactly 42 data rows on Monday:

```tsv
source	interface	complete	service_filter_confirmed	visible_service_filter	service	visible_service_options	all_ratings	restaurant_key	source_key	source_date	date_semantics	pagination_complete	count_observed	observed_at	expected_count	1	2	3	4	5
```

For each independently observed cell, enter `vendor`, `authorized_visible_ui`,
`Все сервисы`, `vendor_all`, `Еда|Деливери`, `review_date` only if those
facts are really verified. The five count columns must each contain an explicit
non-negative integer (including 0 only for actually observed zero); the
`expected_count` is the separately visible total, not a sum invented by the
worksheet. The true/false assertions are literal `true` only when proved.
Missing/ambiguous/capped data cannot pass.

**Rating worksheet** `ratings.tsv`, exactly 14 data rows:

```tsv
source	interface	complete	service_filter_confirmed	visible_service_filter	observed_services	restaurant_key	source_key	rating_observed_at	rating	forecast_observed_at	current_user_rating	next_user_rating	number_of_five_star_reviews	needed_confirmed
```

Enter actual `vendor`, `authorized_visible_ui`, `all`, `eda|delivery` only
when confirmed in the permitted visible interface. The six required territory
rows must have all five forecast fields including actual provider displayed
positive needed count and increasing next rating. For the other eight rows
leave all five forecast columns empty (retain their tab separators). No
guessed forecast or Maps field is accepted.

Run these two independent local commands from the #647 checkout. Each produces
a new private file containing the **existing** owner-accepted snapshot and
preserves the oldest actual evidence timestamp. The original source worksheet
is neither uploaded nor sent by this script.

```bash
python scripts/vendor_report_preflight.py digest --mapping mapping.json --capture counts.tsv --capture-format tsv --output counts-snapshot.json
python scripts/vendor_report_preflight.py ratings --mapping mapping.json --capture ratings.tsv --capture-format tsv --output ratings-snapshot.json
```

The same JSON adapter and server parser are used after worksheet translation;
there is no second calculation, no duplicate ingestion, and no inferred
completeness. Check successful local output, then ingest each valid snapshot via
the existing separately authorized owner field (or the independently approved
scoped collector envelope option). Verify readiness as above before 15:30 MSK.
If either command fails, do not submit that card's data or bypass its checks.
If the data source cannot yield the complete evidence in the freshness window,
tell the owner which verified input is missing. Synthetic worksheet success
does not establish the provider's actual UI or authorization.

### Independent report-cycle orchestration (OFF, adapters not commissioned)

`scripts/vendor_report_cycle.py` adds a separately injected one-shot capture →
existing #647 preflight/normalization → existing scoped collector receiver
boundary. No production service, timer, Browser automation, token,
owner session, live selectors or source grant is added. A separate opt-in
HTTPS receiver port is described below; it is not commissioned. There is deliberately
no CLI which contacts the provider. The existing rolling order-alert reader is
not used or changed. The new flag `WOKKER_VENDOR_REPORT_CAPTURE=1` is OFF by
default and insufficient by itself: an independently verified protected
report-source authority reader, confirmed schedule UUID/exact current 14-point
mapping digest, real provider method and two write-only recipient credentials
are required. The actual approved provider grant must cover aggregate and
forecast acquisition and transfer; the order standing grant is not that proof.
Only the report adapter may use the private claim directory (uid-owned 0700,
local durable filesystem, no shared order profile or spool).

The two local capture slots are Mon/Wed/Fri 14:30–14:40 for ratings and
14:40–14:50 for closed-date digest. A separate locally durable once-per-date/
kind claim precedes source access; no restart, retry, extra polling or backfill
is triggered by this module. The adapter must invoke the supplied live guard
before every visible operation; it must stop on page/account/permission change,
provider block or unsupported UI. A port exception records a durable report-
source stop shared by both report kinds, with manual verified investigation
before any restart; no auto removal even next date. A validly returned but
incomplete evidence snapshot rejects only its own card. The authority
is bounded, rechecked before capture and transfer, and mapping/grant
change fails closed. All evidence timestamps must be real and from within
this capture; no future or stale data. The processor calls the exact existing
`vendor_ratings` or `vendor_digest` scoped receiver at most once after successful
existing preflight; it requires exact 200/accepted/count acknowledgement.
An ambiguous result (including replayed acknowledgement) is not retried. The
existing 15:30 Telegram sender is not called, and actual selected schedule
readiness must still be inspected independently. No Maps, personal/source IDs,
credentials, raw HTML or forecast arithmetic is permitted in snapshot data.

Operational blocker: no actual redacted authorized report DOM/visible export
has established exact closed review-date 14×3 count cells including independent
totals and observed zeros, both services, 14 displayed ratings, and six
provider forecasts. Capture port remains unimplemented, intentionally. The separately tested HTTPS
receiver port is implemented but not commissioned. To finish automation: obtain a separately approved
read-only source sample with exact labels/controls and pagination proof,
verify it against the current owner-confirmed private mapping and known scope,
build and test selectors for that exact visible UI in isolation, separately
verify scoped collector provisioning/schema, TLS host/source and two credentials,
then test one observed report cycle without Telegram dispatch. No synthetic
fixture or merge alone makes the actual source ready. Until then use the
authorized worksheet fallback if all required facts can be observed.

Synthetic tests exercise the actual preflight contract and the receiver boundary
for both scopes, once-only claims, OFF/authority/time/scope/mapping guards,
missing data, one-service-only, future evidence, revoked authority, source stop,
and ambiguous receipt. No live production ingress or provider page verified.

### Narrow HTTPS receiver port (OFF; no production credential provisioned)

`scripts/vendor_report_receiver.py` implements the existing receiver callback
for the two report scopes only. It never signs into Vendor, reads source/owner
credentials, calls Telegram or dispatch, runs itself on startup, or retrieves
tokens. A caller must separately activate both the report capture gate and
`WOKKER_VENDOR_REPORT_RECEIVER=1` after real authorized source and destination
provisioning. The existing scoped collector owner UI must independently mint
one current credential per scope, with exact current 14-point mapping and
revision and expiry <=30 days. Do not copy tokens to chat, environment,
repository, logs or a browser. Use an operator-approved, separately mounted,
uid-owned 0700 private directory with distinct regular files
`vendor_digest.authorization` and `vendor_ratings.authorization` (uid-owned
0400 or 0600, no symlinks or extra hardlinks). File contents must be precisely
the one-time `WokkerCollector UUID.token` header value, optional single newline;
the port validates format before network. Never reuse the order-alert transport
token or any other scope.

The endpoint is compiled in as `https://wokkeruser.ru:443/api/internal/yandex-collect/vendor_digest`
or `vendor_ratings`. System trusted CA, CERT_REQUIRED, hostname verification,
TLS >=1.2, no key logging, direct transport/no proxy or configurable URL.
Before authentication/connect and again immediately before the single POST
the same report authority guard is required. Canonical existing validated
collector envelope JSON is checked for narrow report shape and bounded to
500000 bytes; no cookies, query parameters, origin, redirect or retry. Socket
timeout 10 seconds per operation; response body at most 4096 bytes, only
application/json UTF-8/identity, duplicates and ambiguous headers rejected.
Exact HTTP 200 response keys `accepted,count,replayed`, boolean accepted true,
integer expected count, bool replayed; the one-shot orchestration only
accepts replayed false, otherwise uncertainty with durable claim retained.
No remote response body or exception contents appear in diagnostics. Confirm
server owner ID/admin/collector flags, exact all-service digest flags and
restricted schema/role, and actual verified TLS topology before any live POST.
Do not broaden server trust or disable certificate checks.

Offline tests include protected file/flag/scope and body shape/size rejection,
exact host TLS context, single request/no retry on redirect, timeout, malformed
or excessive response, wrong count, replay or guard revocation. A synthetic
loopback bridge exercises the actual aiohttp collector route/auth/JSON parser
and actual digest/rating server parsers for both report kinds; it does not
prove public TLS routing, actual credentials, database readiness or source
UI. Remaining implementation gate is the separately authorized exact visible
source selector and proof of actual complete review-date cells/rating forecasts.
Existing order-alert collector and 15:30 sender remain untouched.

### Monday operator checkpoint (authorized visible evidence only; no manual send)

- 14:25 MSK: confirm current owner/role, selected exact schedule UUID,
  6/14 current mapping revision and both credentials (if using scoped intake),
  unchanged topic, Monday/Wednesday/Friday 15:30 and periods 3/2/2 to 1.
  Do not change map/scope after capture: count tables store exact canonical
  keys/day/service but not source mapping revision. Mapping change disables
  schedules; do not re-enable against an earlier same-day aggregate. If
  mapping changes, independently recapture both cards under new revision.
- Existing selected sender flags, verify read-only: `WOKKER_YANDEX_RATINGS_ADMIN=1`,
  `WOKKER_VENDOR_REVIEW_ADMIN=1`, both owner IDs match actual owner,
  `WOKKER_YANDEX_RATINGS_SEND=1`, `WOKKER_YANDEX_RATINGS_WORKER=1`,
  `WOKKER_YANDEX_OVERVIEW_ENABLE=1`, `WOKKER_VENDOR_REVIEW_AGGREGATE=1`,
  `WOKKER_VENDOR_ALL_SERVICE_DIGEST=1`, and the exact selected
  `WOKKER_YANDEX_RATINGS_VENDOR_ONLY_SCHEDULE_ID`. Scoped intake additionally
  needs `WOKKER_YANDEX_COLLECTOR_ENABLED=1`, actual private schema and exact
  nonexpired per-scope credentials. The new draft capture/receiver flags
  must stay OFF unless separately commissioned; fallback works through
  the existing authorized owner snapshot fields and no draft release.
- 14:30–14:40: permitted visible independent ratings for all 14, forecasts
  only required for six exact territory keys; source both services, no Maps.
  14:40–14:50: permitted 42 independent all-service count cells (actual
  review dates 25–27 Dec, both services, every rank and observed zero).
  Each snapshot accepted within ten minutes of oldest actual evidence,
  on 28 Dec; do not fill blanks or borrow alert/legacy Eats counts.
- 15:00: verify receipt for counts = 42 restaurant-days and actual total;
  ratings accepted = 14. For the selected schedule owner readiness must show
  scope/service/aggregate ready and period Dec25–27, network14/territory6,
  network rating complete, 6 ratings/6 forecasts; verify both PNG previews.
  Ratings are fresh at send only if oldest observation <=90 min before send.
  Digest must be accepted complete same-day all-service closed period.
  Missing evidence blocks only its own kind, no fake zero or fallback Maps.
- 15:30: existing scheduler handles each kind independently, one durable
  claim per due slot. Check actual dispatch state/receipt afterward; unknown
  attempted/unconfirmed never retry. No unscheduled manual send, no
  duplicate. If provider authorization or visible closed-date/forecast
  semantics remain unavailable, report the exact missing source proof.


### Legacy visible rating-panel layout: operator transcription only (superseded by visible-ui)

Visible `/places` list presents a heading `15 ресторанов`, selector
`Все доставки`, sections `Отключены` (one `Отключён`) and `Включены`.
Expand `Показать все`; verify exactly 14 connected visible rows, matching
all 14 addresses in the already owner-approved protected mapping. Do not
change any restaurant, button, setting or service; never click `Отключить`.
The list number is the overall composite, whose detail basis reads
`Основан на оценках пользователей и кол-ве отмен на стороне ресторана`.
The same detail has a distinct `Оценка пользователей X`, `Рейтинг отмен Y`,
and `Оценка пользователей: X` near the note
`На основе 200 последних оценок. Чем новее оценка, тем больше она влияет на рейтинг`.
The visible forecast wording is `Еще N пятёрки, и оценка пользователя вырастет до Z`.
It concerns the **user-rating component**, not the overall composite. Do
not mathematically infer or relabel the overall rating following these N fives.
The detail does not itself show the address: verify the exact connected list
row → its own visible detail navigation for each of the six selected points.
For this legacy fixture, if identity or displayed composite differs, stop. For current verified detail-first evidence, use the revised visible-ui path below instead. Record actual times.

The label `Все доставки` **does not alone prove both Еда and Деливери**.
Before marking `service_filter_confirmed:true`, there must be independent
current evidence that the authorized restaurant rating covers both services.
If it is unavailable, the rating card remains blocked. Never assert the flag
just because this parser exists. The closed-date digest similarly needs actual
review-date semantics; historical day group headings or order prefixes alone
do not establish publication dates. This change does not add a source reader,
collect site data, identify a live URL/ID, modify the protected order collector
or change the automatic sender. It is not proof of actual source completeness.

Optional offline input `--capture-format rating-panel` is a strict operator
JSON transcription of visible text, tested with **synthetic** fixtures only.
Required top-level keys: source vendor, interface authorized_visible_ui,
service_filter_confirmed (independently verified), observed_services list eda
and delivery, list_heading, list_filter, enabled_heading, disabled_heading,
expanded_visible true (actual completed expansion), list_observed_at actual,
excluded_statuses one `Отключён`, rows exactly 14. Each row has
restaurant_key, source_key (approved exact address), status_text
`Подключён`, rating_text (numeric list rating). For exactly the six selected
points add detail: navigation_verified true (actual exact list row),
observed_at, overall_rating_text, overall_basis_text, user_rating_text,
cancel_rating_text, user_detail_text, user_basis_text, forecast_text.
No URLs, order numbers, comments, raw IDs or guest data. No guessed statuses,
values or timestamps. Example syntax (all numbers and names synthetic) is
`tests/test_vendor_report_cycle.py::panel_fixture`. Invoke:

```sh
python scripts/vendor_report_preflight.py ratings --mapping mapping.json \
  --capture visible-panel.json --capture-format rating-panel --output ratings-snapshot.json
```

This uses the unchanged existing exact rating preflight and oldest actual
time; output includes composite values for 14, confirmed user-rating forecast
only for the six points, no Maps; no network or output on any failure.


### Revised supervised visible UI evidence (28 Dec 2026; OFFLINE only)

Manual owner-visible inspection confirmed a workable closed-date route and
individual rating details. This is **not** a commissioned automated collector,
provider authorization, live DOM selector, or permission to access a protected
profile. The earlier `rating-panel` transcription is retained for old synthetic
fixtures only: its list summary is not authoritative. Use `visible-ui`.

**Rating**: the connected /places list (14 of 15, one disabled excluded) is
identity evidence. For **each of all 14** exact addresses, use its own visible
information/rating detail; the detail composite is authoritative even when
the list summary differs (four discrepancies observed on 28 Dec). Confirm
the visible rating basis, user's separate rating, rating of cancellations and
the user-detail basis as described above; retain forecasts only for the six
selected points. Visible link «Посмотреть отзывы» opens the matching restaurant
review list; confirm explicit «Все сервисы» and «Еда», «Деливери» options
independently, not just «Все доставки». Record real times and never invent
a rating or estimate how many fives are required. The v2 fixture uses the same
header as rating-panel, but requires detail on every connected row and accepts
the nonauthoritative list/detail numeric difference. Forecast wording is
required only for selected six points. No raw identifiers or URLs.

**Digest**: select individual closed-day calendar range from=to, not a rolling
heading or order date. Verify the complete 14 active-point selector and both
services; then for each of 42 Monday point/day cells record the independent
visible heading total, exact single-point selection and displayed cards.
Each card is normalized solely to approved point key/address, visible=true,
and the five displayed SVG-star colors: leading solid rgba(0,0,0,0.87),
then gray rgb(227,232,234). Other colors, inconsistent order, zero stars or
unreadable card fail closed. Visible cards with no rating weight are still
counted: weight is not dispute/removal evidence. Independently visit the
14-active-point single-day view for each date and use visible «Посмотреть ещё»
until final heading total and all cards agree. Compare exact per-point/rank
counts for that day between the independent paths (the three actual visible
day headings on Dec 25–27 were 72/74/94, 42/42 cells reconciled; test ratings
and point counts are synthetic). No identifiers retained or reconstructed.
The operator has to attest unique visible cards and cumulative append without
overlap in every page; the adapter cannot independently prove this from colors.

Normalized JSON `source=vendor`, `interface=authorized_visible_ui`,
`complete=true`, `cells` and `network_days`. Every cell has
restaurant_key/source_key, dates from_date/through_date, date_semantics
review_date, visible_service_filter «Все сервисы», visible_service_options
[«Еда», «Деливери»], all_ratings=true, selected_points (exact singleton),
heading_total, pages. Each independent network_day has the same fields
except restaurant_key/source_key, and selected_points exactly all 14.
Every page has observed_at, independent heading_total, new_cards only
(newly visible normalized cards as described above), cumulative visible_count,
more_text («Посмотреть ещё» when another page remains, empty when complete),
unique_visible=true, append_verified=true. Actual visible zero requires
one empty final page with heading zero; no empty substitution. Conservative
limit 199 cards per single-day view; if exceeded, no claim of completeness.
Each network_day covers all points exactly, including observed zero. The
complete proof must fit the existing ten-minute freshness window; oldest
source observation (including independent network evidence and the list
identity evidence) controls receipt. No new ingestion, store, scheduler,
transport, capture call or data access. Both cards pass the existing strict
preflight contract. If scope, card structure or independent totals change,
stop; no auto retry. Example shape: synthetic `visual_digest_fixture`,
`visible_rating_fixture` tests in `tests/test_vendor_report_cycle.py`.

```sh
python scripts/vendor_report_preflight.py ratings --mapping mapping.json \
  --capture ratings-visible.json --capture-format visible-ui --output ratings-snapshot.json
python scripts/vendor_report_preflight.py digest --mapping mapping.json \
  --capture digest-visible.json --capture-format visible-ui --output digest-snapshot.json
```

Actual automated source access and the scoped HTTPS receiver remain OFF and
uncommissioned. Manual proof does not grant standing automated access. Never
store or transfer raw source cards, customer names, order IDs, comments,
hidden responses or cookies. Only the normalized aggregate payload is an
eligible output; existing per-scope credential and separately approved
provider authorization are required before any future automated commissioning.


### Wednesday 30 Dec 2026 15:30 MSK operator gate (no live source automation)

The approved schedule is **Mon/Wed/Fri 15:30, periods 3/2/2 closed days**.
Wednesday is 28–29 Dec, not 27–29: the Sunday 27 Dec was already in Monday's
report. Do not recover/replay Monday's two cards or use its observations for
Wednesday. Exact scope remains all 14 active restaurants for independent
source completeness and only the six configured territory restaurants for
rendering. No Maps data or forecast inference.

- 14:30–14:40 MSK: separately authorized visible individual ratings for all
  14 points, exact six provider-displayed growth forecasts. Use detail, not
  stale list summary. Preserve oldest actual timestamp, submit within 10 min
  of evidence and ensure at most 90 min old at send.
- 14:40–14:50 MSK: independently verified **28 point/day cells** (14×2),
  28 and 29 Dec, all five rank counts including explicit zero, actual
  review-date filter, both service choices, full uncapped pagination.
  Reconcile against two independent network day views, not order groups.
  Use the normalized `visible-ui` preflight; reject missing/extra cells,
  unknown date, duplicate/partial list, unsupported cap/filter or disagreement.
- 15:00: check actual current date/schedule mapping and independent receipt
  for both payloads. Digest must show 28 restaurant-days, rating 14 network
  points and six forecasts. Existing owner-approved transfer only; no
  automated capture or receiver commissioning in this draft. Exact fresh
  actual evidence required, never a fixture or old snapshot.
- Before 15:30: read-only readiness of the exact selected schedule, period
  28–29 Dec, six territory ratings/forecasts and full all-service matrix.
  Approved #779 PNG sorts Vendor rating descending, then confirmed
  number of fives ascending, with no Maps. Do not change image or schedule.
- After 15:30: verify two independent durable dispatched receipts. An
  attempted/unconfirmed or already sent kind must not replay. #778
  diagnostics and #780 proven-unsent recovery are separate; an old
  Monday recovery grant cannot authorize Wednesday and missing receipt
  alone never proves no upload. Ordinary schedule/dedup unchanged.

This is an offline operator checklist and synthetic regression only; do not
infer real source permission, automate a browser, activate either new
capture/receiver flag, change credentials or transfer data. If actual
authorized source data cannot be complete within its freshness window,
leave that card blocked; do not extend timestamps or fill missing data.
