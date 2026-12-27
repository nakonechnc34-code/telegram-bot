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

## Fixed observation stop diagnostics

The existing health wire reasons `observation_changed` and `source_incomplete`
remain unchanged. The reader journal now emits a fixed
`VENDOR_PERIODIC_PHASE` (startup identity/profile/config/browser launch,
saved snapshot/ledger/proof, live browser read, compare, comment read,
final snapshot guard, proof/state publish or bounded wait) and, when provable,
fixed `VENDOR_PERIODIC_DETAIL`. Comparison failures distinguish stale/nonincreasing
observation time, changed rolling window, missing previous identities,
changed group/rating, mixed changes, invalid saved/current proof. A failed
exact comment card identifies pre-read vs post-read comparison; a final
rendered set mismatch remains distinct. No change to source identity, proof,
TLS, route, freshness, permission, lease or claim gates.
With unapproved group recovery OFF, preserve the original comparison detail
rather than replacing it with a generic group recovery check. Active approved
recovery still has all previous exact guards.

For a validated same-window comparison that finds drift,
`VENDOR_PERIODIC_OBSERVATION_COUNTS` contains only bounded non-negative numeric
aggregates (previous, current, common, missing, changed, changed_group,
changed_rating). A missing or malformed proof does not get invented counts.
No IDs/order numbers, addresses, comments, raw capture, hashes, secrets,
exception text or provider URLs. Fixed journal markers are data-minimized.
The historical failed candidate is not saved; new logs only diagnose future
events and cannot establish the exact root cause of the earlier 16:18 stop.

Read-only operator can check the unit state, fixed journal markers, and
validate the saved snapshot at its own actual observation time using the
existing private source mapping/grant and exact pins. It is not stale
merely because it was captured earlier: saved evidence validation uses its
own time, while a live fresh observation requires current time and grant.
Do not start the reader, clear files or revive sends for diagnosis. A normal
supervised Chrome profile read can change its own cache; separately authorize
such a capture, process identity comparison only in protected memory,
output only aggregate deltas. A saved valid snapshot does not prove that the
live provider page was available/complete at failure.

The already-released `VisibleTotalIncreased` ordinary partial-mode bounded
defer still requires same-day same-grant prior proof, valid current page,
max two next normal cycles with checking health and no staged transfer.
No automatic retry for `observation_changed` is added: a temporary-looking
rendered mismatch can still conceal genuine lost/changed prior witnesses.
Synthetic tests verify transient-looking restored DOM and persistent drift
both remain strict stops; an actual authorized complete comparison proving
the exact transient class is required before considering a narrower
automatic continuation. Do not ignore a missing/changed rating or group,
rebaseline silently, retry an attempted send, or combine standing grants
with incompatible group recovery. Source root cause and actual fix
remain unproven until fresh source evidence is available.
