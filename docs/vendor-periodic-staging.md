# Vendor — постоянное защищённое чтение и staged transport (OFF)

Цель: каждые 300 секунд получать полный обычный видимый экран Vendor,
не зависеть от ChatGPT. Источник и отправка новых отзывов — разные
контуры. Разделяем три результата:
- автоматическое чтение и staged snapshot на VPS каждые 300s — код готов
  условно, разрешение и фактический запуск ещё не подтверждены;
- передача staged snapshot по постоянному mTLS — listener работает
  независимо, WOKKER получает и принимает снимок только через ручной #649;
- автоматическое принятие в live очередь и отправка отзывов — не включены
  и не реализованы в этом релизе. Alert — отдельное, opt-in сообщение.

Видимый номер заказа + ресторан — наблюдение, не доказанный стабильный
feedback ID; «Сегодня/Вчера» — группа экрана, не время публикации.
До отдельного подтверждения поставщиком разрешённого регулярного чтения
и стабильного контракта идентичности/комментария не запускать reader.
Не обходить CAPTCHA, ограничение, логин, платный API или лимиты.

## VPS — два выделенных процесса

1. Установить reviewed checkout этого exact SHA в /opt/wokker-vendor,
   root-owned и non-writable для service accounts, со всеми зависимостями
   из существующего pinned Playwright VPS install (#634). Используется
   уже проверенный обычный Google Chrome, не заменять браузер и не
   добавлять stealth/no-sandbox. Действующий `wokker-browser` не root,
   `wokker-transport` без входа; не дать второй группе доступ к профилю.
2. Отдельно создать Linux group `wokker-vendor-stage`, предоставить её
   только этим двум служебным пользователям. Root создаёт
   `/etc/wokker-vendor-periodic` owner root:stage 0750 и
   `/var/lib/wokker-vendor-periodic-stage` owner wokker-browser:stage
   **02750**; проверяет отсутствие расширяющих ACL, symlinks и доступов
   иных пользователей. Профиль `/var/lib/wokker-browser/vendor-profile`
   owner browser 0700. Не переиспользовать прежний outbox / review state.
   Не менять/копировать пароль, cookies, профиль или существующую очередь.
3. Подтвердить разрешение поставщика именно на периодический видимый
   сбор и, если нужно, чтение видимых комментариев. Root кладёт точный
   JSON реестра (14 текущих активных ресторанов, закрытая точка исключена,
   обе службы через «Все сервисы») в `manifest.json`, owner root:stage
   0640. Root кладёт `grant.json` в той же директории с такими же правами:
   поля `version="wokker-vendor-periodic-v1"`,
   `purpose="read_only_stage"`,
   `provider_permission_reference` = неприватная ссылка/номер **реального**
   подтверждения, `provider_allows_periodic_visible_read=true`,
   `provider_allows_visible_comments` = отдельный действительный допуск,
   `until` ISO timezone (не более 31 дня),
   `point_count` = точное число активных точек,
   `manifest_sha256` = SHA256 canonical JSON
   (`sha256(wire.encode(mapping)).hexdigest()`),
   `generation,binding,mapping` = существующие exact source/primary
   binding/registry UUID. Файл фиксирует проверенное разрешение
   оператора; сам по себе он **не является подтверждением от Яндекса**.
   Не генерировать фиктивные placeholder/permission, не начинать работу
   при отсутствии источника или разрешения. Revocation/expiry/drift
   останавливает работу, без автоматического восстановления.
4. `reader.env` root-owned в той же директории: точные проверенные
   `DISPLAY` и `XAUTHORITY` уже защищённого локального X-display
   (без TCP/X11, ручной вход через прежний SSH/VNC tunnel при необходимости).
   Не запускать второе Chrome с тем же профилем. Скопировать
   `deploy/wokker-vendor-periodic-reader.service` в systemd, daemon-reload,
   отдельно утвердить запуск. `systemctl start wokker-vendor-periodic-reader`
   только после выполнения 1–3. Нет Install/Restart: ручной запуск после
   расследования ошибки; работает непрерывно пока действует разрешение.
   Проверяет chrome://sandbox, обычный rolling URL, неизменные все фильтры,
   строгий реестр, уникальные видимые заказы и полную пагинацию. Не
   переключает чекбоксы или логин автоматически. Первое чтение/смена
   даты — silent baseline; при same-day пропавшей/изменённой записи
   останавливается, не признаёт её новой. Local staged snapshot
   обновляется атомарно только после полной валидации. Не хранит историю
   сырых снимков или текст гостя, только latest и aggregate heartbeat.
   Состояние комментария считывается только с exact новой текущей
   видимой карточки (order/address/day/rating, уникальный header и
   rendered leaf); отсутствие — только при доказанном отсутствии
   видимого блока, а не при ошибке. Проверены реальные исходные формы
   with/without comment у #635; текущий живой DOM и автоматическое
   получение текстов не подтверждены этим выпуском. Публикуются
   агрегаты visible/absent, текст не переносится и не сохраняется.
5. Отдельный mTLS listener: защищённая PKI (CA, server certificate/key
   с точным IP SAN, exact client leaf fingerprint; отдельное согласованное
   время жизни, не общая TLS CA и не новый публичный доступ). PKI хранить
   root 0700/0600, не в repo/chat. `transport.env` root-owned содержит
   точные `BIND_IP` и `PUBLIC_IP`; срок TLS проверяется на каждом handshake, CA/leaf pin обязательны. Для немедленного отзыва остановить listener, удалить/отозвать grant, закрыть сетевой ACL и снять WOKKER разрешение; замена systemd LoadCredential требует перезапуска, старый pinned cert не продлевается автоматически. Сетевой ACL только согласованный
   клиент, без открытых произвольных портов. Скопировать
   `deploy/wokker-vendor-periodic-transport.service`, запустить только
   после диагностики реального маршрута и сертификатов.
   Он не имеет доступа к browser profile и запускается под
   wokker-transport, systemd LoadCredential с теми же строгими ACL #642.
   Exact Host, TLS CA и leaf fingerprint обязательны. GET возвращает
   текущий полный staged snapshot, фиксирует его на 5 минут (не старше
   10 минут, тот же Moscow day), ACK — точный digest и durable marker.
   Следующее чтение не изменяет выданный snapshot. Неверный ACK,
   отозванный grant, stale/stopped heartbeat, неполное/изменённое содержимое
   отказывают. Истечение lease допускает новую свежую сверку #649,
   но не повторную отправку. Receipt подтверждает только transfer, не
   Telegram. URL health отдаёт только aggregate status.
6. На Amvera — **новые** `WOKKER_VENDOR_PERIODIC_*` настройки:
   `TRANSPORT_ALLOWED=1`, `RUN_ID,IP,UNTIL,TOKEN,SERVER_CA_PEM,
   CLIENT_CERT_PEM,CLIENT_KEY_PEM` (exact existing observation pins/token,
   validated new dedicated PKI, max31-day expiry). Existing
   WOKKER_VENDOR_OBSERVATION_* flags and source authorization still
   mandatory. Старые reverse one-shot startup/probe выключены;
   `WOKKER_VENDOR_REVERSE_SNAPSHOT_REVIEW_ENABLED=1`,
   `CURRENT_ALLOWED=1`, `WOKKER_VENDOR_OBSERVATION_SEND=0`;
   при двух одновременных source contexts отказ. Старый ручной one-shot
   работает неизменно при periodic OFF. Admin → Отзывы и жалобы →
   «Постоянный сбор Vendor» показывает last attempt/verified, stopped,
   stale и причину. #649/#651 получает staged snapshot **только с явного
   owner review**, exact action, точный комментарий подтверждает человек,
   durable claim и две территории без повторов. No auto dispatch.
7. Optional separate health alert migration
   `docs/sql/wokker-vendor-periodic-health.sql` (PG17, code first OFF,
   separate approval, backup/rehearsal). Two additive tables, no review
   queue change; aggregate status persistence retains last verified even
   if VPS network disappears, and one open incident with immutable
   primary binding/current recipient (runtime UPDATE permitted only for state, receipt, closed_at). Enable separately
   `WOKKER_VENDOR_PERIODIC_HEALTH_MONITOR=1` for actual 300s WOKKER
   health polling; it never sends review messages. After separately
   approved verified primary Telegram destination, set
   `HEALTH_ALERT_ALLOWED=1` and `HEALTH_ALERT_BINDING=<exact primary revision>`.
   Existing owner/topic/territory and test receipt rechecked before
   committed attempted claim, then again before Telegram. One fixed
   failure message per continuous incident, no guest data, no repeat
   after uncertain response, a new incident only after confirmed healthy.
   Unknown recipient/config fails closed. Do not send live health alert
   until approved. Migration can rollback transaction before commit;
   after actual incident records retain them; stop flags rather than drop.
8. Stop via systemctl stop both services; revoke grant first if source
   permission withdrawn. WOKKER flags OFF, health monitor can remain
   until explicit stop. No credentials in journal; no auto login or
   retry. No overwrite of working baseline, scope, keys or group.

## What remains unproven in production

Real provider authorization for unattended UI, exact current DOM and
comment identity/completeness, authenticated persistent network/pins,
separate approved health alert target, production SQL and real Telegram
review delivery. Tests use actual loopback mutual TLS, isolated PostgreSQL,
browser fixtures and mock provider. Stable feedback identity and
publication semantics are not inferred from order number. Do not use
metadata-only staged comment state as operator attestation or activate
automatic review delivery.


## Optional order-observation proof transfer (OFF, separate authorization)

The normal v1 snapshot and metadata-only comment classification remain
unchanged when `WOKKER_VENDOR_PERIODIC_ORDER_PROOFS` is absent/0.
This optional source-side extension does **not** dispatch Telegram messages
or claim stable review IDs/publication timestamps. It prepares individual
proofs for a future, explicitly approved one-alert-per-order contract.

Only after actual authorization to read **and transfer** visible guest comments,
root creates `alerts-grant.json` in the same restricted configuration directory
(root:stage, 0640, no extra ACL). Exact fields:
`version="wokker-vendor-order-alert-proof-v1"`, `epoch` canonical UUID,
`not_before`/ `until` timezone ISO (max 24-hour window, within existing grant),
`base_grant_sha256` exact SHA256 of existing grant.json bytes,
`provider_allows_comment_transfer=true`, and
`provider_permission_reference` real authorization reference.
Existing grant must allow visible comments. No placeholder authority.
Set `WOKKER_VENDOR_PERIODIC_ORDER_PROOFS=1` separately in reader and
transport service environments; restart only following approval. Source package
must include `utils/vendor_order_alert_proof.py` and
`utils/vendor_observation_outbox.py` in addition to existing exact modules.
No change to the protected profile or original transport endpoint.

New proof capture requires a previously verified snapshot at/after the new
permission start. Existing known rows are not retroactively made new. Each
genuine newly observed current-day order is matched to the exact rendered card,
comment block or verified absence; contact-like details/URLs are redacted and
text bounded before private storage. No raw guest text in journal or v1 wire.
Proofs are revalidated on subsequent ordinary visible reads while current and
within 10 minutes; changed/missing/ambiguous cards or permission stop the loop.
The current private proof file is replaced atomically, access mode 0640 in the
restricted stage directory. Graceful stop removes it; after crash fail-closed
health/grant/age guards forbid serving and operator must remove the stale file
before reauthorization. No uncontrolled history retained. Permission rotation
requires stopping both services and discarding stale proof file explicitly,
not resetting latest observation baseline.

The separate GET `/vendor-periodic/order-alert-proof` is available only after
a successful exact mTLS GET snapshot lease; it binds canonical snapshot SHA,
epoch, visible order/restaurant/day/rating and first observed current-day time.
Independent proof GET, wrong client, revoked grant, stale/changed snapshot or
ACK'ed lease refuse. An old leased proof survives a newer coherent staged
snapshot only in the same bounded lease; entries beyond the 10-minute TTL
are monotonically removed before a reply, not allowed to poison healthy source
status or returned as stale text. Source private spool is pruned at next read. Receiver must validate exact proof
and route before any irreversible action. No sender enabled by this release.


## Optional bounded standing order authority (OFF; separate provider approval)

This is **not** an extension of a provider authorization by the program. The
ordinary v1 alert grant still has its exact 24-hour limit. If the provider
actually authorizes unattended periodic visible reads and transfer of order
comments for a longer explicitly bounded period, an operator may provision
the separate standing scope below. The base read grant already binds the
exact restaurant manifest, generation, mapping, primary binding and source
permission; the standing alert authority cannot outlive or widen it. Existing
owner and immutable two-territory route/claim checks remain mandatory.

The root-owned standing `alerts-grant.json` uses exact fields (same restricted
root:stage 0640 location, no extra ACL):
- `version:"wokker-vendor-order-alert-standing-v1"`, new `scope_id` canonical UUID,
  `scope:"periodic_visible_order_alerts"`, `technical_lease_seconds:300`,
  `route_sha256`: exact verified current WOKKER two-territory route digest
  (including both immutable binding revisions; never infer or expand);
- `not_before` and `until` actual timezone ISO start and end (maximum 31 days,
  within the verified provider permission, existing base grant, transport and
  certificate validity; no indefinite grant or backdated observations);
- `base_grant_sha256` exact SHA256 of current root grant bytes,
  `provider_allows_comment_transfer:true`,
  `provider_allows_standing_comment_transfer:true`, and
  `provider_permission_reference` the real standing authorization reference.
  An operator flag, fabricated reference or internal company permission alone
  does not establish provider authorization.

Set `WOKKER_VENDOR_PERIODIC_ORDER_STANDING=1` explicitly in both VPS services
and Amvera, ordinary `PARTIAL_PROOF=1` and source `ORDER_PROOFS=1` as already
required. Signed recovery mailbox, static cutover proof, one-off group
recovery, cutover recovery read/send and AUTO_DISPATCH are incompatible with
standing mode; do not silently disable or extend a separately approved
recovery operation. Standing mode requires a separate release/activation
decision and confirmed no active recovery/pending/uncertain operations before
switching modes. The legacy 24-hour workflow remains available with standing
OFF and both standing scope/route digest settings removed.

Compute the scope digest and effective epoch locally from the exact installed
canonical bytes; never send raw grant contents or the provider reference to a
journal/chat:

```bash
python -c 'import json; from hashlib import sha256; from pathlib import Path; from utils.vendor_order_standing_grant import effective_epoch; raw=Path("/etc/wokker-vendor-periodic/alerts-grant.json").read_bytes(); d=sha256(raw).hexdigest(); r=json.loads(raw)["route_sha256"]; print("ORDER_SCOPE_SHA="+d); print("ORDER_ROUTE_SHA="+r); print("ORDER_EPOCH="+effective_epoch(d,r))'
```

On Amvera set the matching `WOKKER_VENDOR_PERIODIC_ORDER_SCOPE_SHA`,
`WOKKER_VENDOR_PERIODIC_ORDER_ROUTE_SHA` and `WOKKER_VENDOR_PERIODIC_ORDER_EPOCH` (derived UUID, not the scope_id),
`ORDER_FROM`/`ORDER_UNTIL` the exact verified root authority window,
`ORDER_SOURCE_OK=1` only with actual standing permission. Existing
`WOKKER_VENDOR_PERIODIC_UNTIL` must not be shorter than the order window and
may not exceed its own authorized transport/certificate validity. No change
to IP, TLS pins/credentials, owner, point manifest, territory binding or
registry generation is implied. Setting a different digest or changing
any byte of root authority creates a different effective epoch: it cannot
carry old first-seen proof into a new scope. Amvera recomputes the exact two-
territory route digest on each intake/claim context, and rejects any mismatch
against the pinned standing route. Do not edit the route grant to bypass a
changed destination. Mode flag and digest mismatch,
missing permission or incompatible recovery settings fail closed.

The existing technical leases are still short and independently checked:
the frozen exact mTLS snapshot lease is at most 5 minutes, bounded by the
standing authority end, source capture age and Moscow date; proof TTL is
10 minutes, claim freshness remains 225 seconds with >75 seconds remaining
authority, and the same exact proof/route/durable claim/dedup gates remain.
Fresh ordinary snapshots may automatically receive another short lease only
while the same immutable standing grant is valid on every check. This does
not renew provider permission or establish new scope/data. Reader verifies the
standing grant before launching the protected profile and before each ordinary
read, rechecks during the bounded wait, and stops on revoked/missing/changed
grant, provider access block or read error. No automatic provider restart or
retry is added; listener refuses proof and ACK on changed active authority.
The existing internal Amvera polling may check health, but cannot read Vendor
or send without the fresh exact permitted proof.

At authority expiry, stop until separately verified new provider scope and
operator approval. No automatic 31-day renewal, certificate extension, new
epoch, historical replay or silent queue reset. If a new grant is required,
use the existing stopped-service rotation procedure and do not backdate its
start; preserve latest baseline, DB seen/claims/routes/receipts and disclose
any gap for exact authorized disposition. Standing order alerts do **not**
authorize or collect closed-date report aggregates, network ratings or
forecasts; those require a separate permitted visible source contract and
fresh independently validated snapshots. No Maps is included.


## Опциональный жизненный цикл исчезновения оценок (OFF)

Не делать вывод «оспорена» только по отсутствию в выдаче. Для действующего standing grant после полного строго проверенного чтения и final snapshot guard можно отдельно согласовать режим `WOKKER_VENDOR_PERIODIC_TERMINAL_MISSING=1` на VPS-reader и Amvera. На VPS он не заявляет терминальное состояние в БД, а формирует кандидат видимости, сохраняет точную метку исчезнувших идентичностей и не создаёт позднее новое доказательство на повторное появление. Receiver в обычной защищённой подготовке независимо проверяет отсутствие изменения общих witness, все исчезнувшие записи в его *прежней видимой* области должны быть terminal baseline/sent/suppressed (у sent есть receipt, raw order number удалён). Любая нетерминальная/неопределённая/отложенная запись или изменившийся witness останавливает подготовку. Транзакция сохраняет историю/claims/receipts и обновляет только фактическую видимость, ON CONFLICT не создаёт повторный claim. Скрытия прошлого Telegram сообщения нет. Новое видимое сегодня — лишь первое наблюдение, не доказанная дата публикации; прежние source/comment/claim проверки остаются обязательными.

Первый запуск: сначала отдельно согласовать и установить exact revision на обеих сторонах в режиме OFF, проверить актуальность standing scope и mTLS pins/маршрутов, остановленную отправку, старый source-stage/receiver feed и отсутствие pending/uncertain/deferred. Без изменения старых файлов вычислить **внутренне** точный SHA256 уже валидированного `latest.json` прежнего наблюдения и задать на VPS `WOKKER_VENDOR_PERIODIC_MISSING_START_SHA=<exact sha>` одновременно с будущим opt-in. Не подменять снимок, не сбрасывать ledger и не подставлять SHA произвольного кандидата. Файл `order-alert-visibility-tombstones.json` (0600) связывает epoch, exact wire SHA и bounded (1500) HMAC идентичности/все witness исчезнувших строк, без raw текста/order номера. Файл имеет приоритет сохранения перед latest; torn publication или потеря записи после bootstrap строго блокирует рестарт. Не удалять/пересоздавать по текущему SHA после activation, не переносить в новую эпоху вручную. Смена grant/SHA или ёмкости требует отдельной сверки. Если source и receiver версии/режимы расходятся, receiver по прежним strict правилам не подтверждает исчезновение. Нельзя отключить механизм и продолжить при потере истории: повторное включение со старым tombstone binding остановится. Контроль после отдельного одобрения: fresh source staging, exact receiver decision с terminal missing=all missing, текущее покрытие 14/14, 2 территории, единственный ACK, неизменные старые sent/receipts, только новые доказанные claims; проверить точное повторное появление без очереди и не отправлять историю повторно.

Ограничение: причина исчезновения из выдачи не известна, пока нет отдельного явного provider evidence; цифры жалоб/похвал и рейтинг отчёта берутся из текущих подтверждённых агрегатов, не из старых Telegram уведомлений. При нетерминальном исчезновении автомат остановится до точной диспозиции владельца, не подавляет незавершённое сообщение.


## Ранняя публикация для обычного standing потока (OFF)

Отдельный source-only флаг `WOKKER_VENDOR_PERIODIC_EARLY_PUBLISH=1` не меняет ни транспорт, ни отправитель. Допустим только уже разрешённый ordinary standing + partial proof; несовместим с ручным recovery/mailbox. Перед отдельной активацией убедиться, что действующий Amvera internal FAST_PULL 30 секунд подтверждён (#699), оба маршрута, grant и TLS-проверки неизменны. OFF сохраняет прежний режим буквально. Никаких дополнительных provider запросов, навигации, частоты или ретраев.

Обычный цикл и так ограничен 300 секундами, серверный claim — возрастом snapshot не более 225 секунд и действующей lease margin. Опциональный планировщик допускает не более 16 фактических DOM comment checks за цикл, оставляя из фактического меньшего остатка (225 секунд минус время snapshot, 300 секунд минус время цикла) консервативный резерв: 30 сек на следующую проверку, минимум 45 сек на полный final guard/proof/publish (адаптация в следующем цикле по измеренному времени +10 сек), 30 сек на внутренний poll, 60 сек на доставку. Прежние scan/cycle guards дополнительно остаются. Это резерв планирования, не гарантия длительности внешних операций; долгий полный read/final guard по-прежнему может не оставить окна отправки. Отложенные проверки явно marked scan_budget, не считаются фактической попыткой. Не ослаблять ни один guard, не передвигать observed_at и не повторять сообщение для улучшения скорости.

Очередность — process-local least-recently-attempted в точном текущем witness ledger, затем oldest first_seen, exact identity only in existing process memory. Повторно появившиеся tombstone по #714 не становятся новыми proof, отсутствующие markers удаляются из планировщика. После штатного рестарта порядок консервативно seed from уже проверенного предыдущего proof, skipped markers остаются unknown; нет отдельного постоянного списка raw IDs, нет изменения ledger/transport schema. При постоянном переполнении/повторных сбоях нельзя обещать конкретный срок каждой записи, но непрерывный нормальный цикл не зависает на двух старейших группах. Любая неполнота/изменение финального снимка или отозванная permission по прежнему strict stop до publication.

Агрегатный journal `VENDOR_PERIODIC_EARLY_PUBLICATION: checks=N age_s=X final_s=Y next_final_reserve_s=Z` при успешной публикации (без IDs/текста) помогает сравнить реальный возраст snapshot и доступное окно; смотреть реальные sent/pending/claim deltas отдельно от ACK. В synthetic fixture старый режим: четыре 45-секундных комментария +30 сек final =210 сек до публикации; 30-секундная задержка poll уже больше 225. Early: две проверки +30 final =120, 30 poll оставляет 75 сек до той же границы; при предыдущем 70-секундном final reserve увеличивается, следующая публикация — 75 сек в fixture. В отдельном synthetic сценарии 44 ранее проверенных witness +37 новых, фактические две секунды на проверку и десять на final guard: OFF проверяет 75 и публикует за 160 сек, ON проверяет 16 и публикует за 42. Если искусственно принять phase poll 30 секунд и длительность полноценной claim+delivery 10 секунд, до неизменных 225/75 границ помещается соответственно 3 и 15 из новых pending за тот же пятиминутный цикл. Это не обещание live latency. До отдельного согласования OFF; не менять DB, Amvera, source timing или production.

### Calendar corroboration at the UTC/Moscow boundary (source-only)
 
The visible UI heading «Сегодня» / «Вчера» is relative, not a publication timestamp. A normal persistent Chromium context explicitly uses the business timezone `Europe/Moscow`; before read and final evidence publication the browser's standard Intl timezone, local date, UTC offset and wall clock are checked against the capture clock. Sandbox, TLS, authorization, scope, profile and navigation are otherwise unchanged.
 
When the UTC calendar date and Moscow calendar date disagree, every visible card must also have one exact same-origin HTTPS anchor with matching single `dateFrom` and `dateTo` dates, corroborating the already-derived relative heading date. The anchor never assigns a date and never proves publication; order-number prefixes are not used. Missing/duplicate/noncanonical/foreign/mixed/mismatched link evidence or an empty list in this window defers the cycle without publishing a snapshot/proof. No raw href or extra query parameters are persisted. After a detected mismatch, no further navigation/read is attempted until the calendars agree; the existing checking health with prior last_success, permission rechecks and watchdog continue on normal cadence. The previous exact stage and ledger are retained.
 
This is a fail-closed source-only compatibility guard. It does not repair previously staged wrong group labels, establish provider semantics, or guarantee overnight capture until an independently authorized actual browser test verifies relative labels and corroboration. A prior incorrect stage may require separate, exact operator-approved source reconciliation; never clear a witness ledger or send old observations to recover it. Source installation is a separate approved step with exact source artifact/hash, unchanged permissions and post-install protected browser verification.


### Quarantined midnight stage: exact one-shot source correction (OFF)

The guarded date-context reader intentionally does not rewrite an older
persisted snapshot made before the guard existed. If a previously staged
relative-heading snapshot was captured while UTC and Moscow dates disagreed,
normal same-window validation can refuse the later corrected visible group.

The separate `WOKKER_VENDOR_PERIODIC_CALENDAR_RECOVERY=1` is never a routine
retry or permission extension. It is allowed only with the existing standing,
partial-proof and terminal-missing source modes, exact unchanged grant, no
mailbox/static recovery, after UTC/Moscow calendars agree, and an independently
verified complete actual provider page. It requires the exact protected old
wire, ledger and tombstone SHA-256 values in
`WOKKER_VENDOR_PERIODIC_CALENDAR_RECOVERY_WIRE`,
`..._LEDGER`, `..._TOMBSTONES`, as well as exact approved counts
`..._SHIFT_COUNT`, `..._UNCHANGED_COUNT` and `..._WITHDRAW_COUNT` (canonical nonnegative decimals; unchanged may be zero).
Operator must obtain those values from the authorized source and independently
inspect the prior stage and actual current full source before allowing one
correction; never infer counts from order-number dates or receiver totals.

Every previously labelled Today order must still exist at exact same point
and rating, with only Today -> Yesterday change, or remain identical Today
and already have an exact active ledger marker. An unchanged nonmarker is refused.
Unchanged markers retain the original first-observed witness, not new eligibility. Previous Yesterday rows
may be unchanged or absent; missing ones use the ordinary keyed tombstone
semantics, not a dispute or delivery assertion. Exact visible date links
must corroborate every current group twice, including final guard after
comment collection. Existing eligibility markers must remain exact and
unchanged; if an older marker changed groups, this operation stops rather
than relabelling or deleting it. Only genuinely new current-day identities
may receive new first-observed markers. Old, withdrawn and tombstone-
reappeared identities receive no new proof. A keyed, private immutable
calendar-context-correction-archive.json binds old and fresh wire digests,
old ledger/tombstone digests, real source observation times and shifted/
unchanged/withdrawn identity witnesses (archive version v2). Existing prior tombstones are preserved.
The source writes archive before any stage replacement and commits healthy
heartbeat last; any torn file set fails closed on restart. A conflicting
archive is never overwritten. Disable one-shot flag after successful
correction; ordinary source validation resumes. This does not rewrite
receiver history, restore Telegram delivery or establish publication time.
Actual source-side operation and receiver acceptance require separate
verification. Synthetic tests intentionally do not claim live recovery.
