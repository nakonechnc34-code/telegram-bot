# Vendor — две независимые территории (V2, OFF)
 
Сохраняются исходные binding, mapping/generation, единственная полная видимая
история обеих служб, глобальный observation_hash, отправленные и ожидающие
записи. Вторая территория не требует расписания рейтингов. Только owner с
действующей superadmin desktop-сессией, а не любой ТУ, настраивает вторую
группу и её отдельную тему. Первая территория по-прежнему определяется
существующей привязкой рейтингов; никаких изменений в ней.

1. Сначала выпустить код с V2 OFF. Отдельно согласовать и выполнить
   `docs/sql/wokker-vendor-observation-territories.sql` на проверенной PG17
   базе с backup/restore. Добавляется только две таблицы в существующей
   закрытой схеме. Runtime не может UPDATE/DELETE immutable route. ACL
   attestation признаёт целую пару, не половину. Migration не создаёт
   записей и не меняет старые таблицы. Если транзакция не завершилась,
   rollback автоматически оставляет прежнюю схему. Для отката после commit
   до первой настройки и route: только при обеих таблицах пустых и
   отдельном утверждении удалить новую пару в одной транзакции. После
   реального маршрута нельзя удалять историю: выключить вторую через UI,
   только после 0 pending/attempted/unconfirmed, оставить таблицы на месте.
   Не откатывать старую версию приложения после добавления таблиц без
   отдельного ACL-плана (старый runtime attestation их отклонит).
2. Включить `WOKKER_VENDOR_OBSERVATION_TERRITORIES_V2=1` отдельно.
   Владелец в Admin → Отзывы и жалобы → Вторая территория выбирает
   зарегистрированного ТУ, отдельную группу (не та же группа с другой
   темой), категории. Сервер сверяет обе территории, точный непустой
   набор активных точек, пересечение, owner, основную binding revision,
   коллизии темы. Изменение первой привязки через старый save запрещено
   при активной второй. Изменение принадлежности ресторана/темы/ACL
   приводит к отказу, не к расширению доступа.
3. «Проверить тему» при отдельном тестовом разрешении
   `WOKKER_VENDOR_REVIEW_TEST=1` отправляет строго одно тестовое
   сообщение без отзывов; используется getMe/getChat/getChatMember и
   точный receipt chat/topic. Attempt коммитится до вызова Telegram,
   неподтверждённый результат не повторяется. 
4. «Включить без истории» только при ранее принятом полном свежем
   текущем снимке (<=10 мин), старом SEND=0, временном REVIEW_ENABLED=1,
   совпадающих pins и обеих полностью пустых очередях pending/uncertain.
   Сохраняются время активации и timestamp принятой базы. Уже встреченные
   оценки, включая те, что были вне первой территории, никогда не
   превращаются в новые. Наблюдение раньше активации не создаёт
   вторую отправку.
5. Существующий #649: полный новый снимок обеих служб → свежая сверка →
   зафиксировать без отправки. Новое событие маршрутизируется ровно в
   одну территорию с разрешённой категорией. В одной SQL-транзакции
   global hash становится pending, его destination revision/territory/chat/topic
   запоминается без возможности изменения runtime. Владелец видит имя
   территории и тему при следующей сверке exact pending, лично подтверждает
   комментарий/видимое отсутствие, отправляет одну. HMAC включает
   реестр маршрутов и выбранного получателя, после durable attempted
   действие ещё раз проверяет текущие ACL/пины/путь. Отправка остаётся
   owner-supervised; неизвестный ответ Telegram не повторяется. После
   завершения очереди подтверждается exact snapshot ACK. При активной
   второй территории старый прямой push/dispatch заблокирован, чтобы
   не потерять routing pin и не отправить в первую группу.
6. Остановка второй территории только с drained queue; history не
   удаляется. Не выключать флаг поверх активной второй: система
   отклоняет обработку, а не возвращает её записи в первую.
 
Дата группы на экране Vendor не доказывает момент публикации. Этот
этап не добавляет автономного чтения или отправки, не меняет источник
или правила доступа к нему. Не проверены реальные две группы, их
состав/права, production DDL, отзывы и реальная доставка; все проверки
изолированы.

## Explicit current-day cutover preserving today's unseen observations (OFF)

When the DB feed is still today's exact accepted baseline but stale, the old
silent activation cannot safely account for new secondary reviews. New opt-in
`WOKKER_VENDOR_TERRITORY_CUTOVER_ALLOWED=1` plus existing V2,
REVIEW_ENABLED/CURRENT_ALLOWED, exact permitted transport and SEND=0. Keep
AUTO_PREPARE, AUTO_DISPATCH and health alerts OFF through operator cutover.
The previous long `WOKKER_VENDOR_OBSERVATION_TERRITORY_CUTOVER_ALLOWED`
is a legacy alias only; leave it unset on new deployments. If both are
explicitly set, differing values fail closed. Only exact `1` enables;
clear both variables to disable.
Owner with tested inactive second group and complete disjoint active registry
uses **Сверить новые оценки обеих территорий**. No writes on preview. Counts
for both territories, filtered current and previous-day baseline are shown.
If acceptable, check confirmation and **Включить и сохранить новые оценки
без отправки**. Re-fetch exact leased source; HMAC includes prior exact wire,
seen evidence and both frozen targets/policies. Any drift, changed/missing
visible witness, overlap, uncovered point, pending/uncertain, prior-day
rollover or stale source rejects the whole operation. Only exact newly inserted
current observations eligible by each route become pending. Previously seen
or previous-day unseen observations are not resent. Real server activation time
is preserved; current approved batch has a transaction-local explicit exception
for prospective routes. All later batches use original strict activation cutoff.
Existing old silent activation is unavailable while this opt-in is ON.

No new migration, no Telegram provider call or ACK in activation. Receiver
preview is read-only, save is atomic across existing feed/seen/routes/second
binding. Comment evidence still required under #649; drain exact pending and
then explicitly ACK the exact snapshot before enabling auto intake (#653).
No proof of publication time or stable feedback identity. Do not retry an
ambiguous activation; refresh owner status. Disable this one-shot flag after
success, do not disable V2 while active. No production/source access included.
