# Vendor: отдельный транспорт наблюдений по заказам

Это отдельный режим для видимых оценок по заказам, а не идентификаторы отзывов
или подтверждённое время их публикации. Он не включает существующие потоки
Vendor/Maps и не подменяет их доказательства. Использование постоянного
чтения должно быть разрешено владельцем данных и поставщиком; при блокировке
или истечении входа робот останавливается, не обходя ограничения.

## Установка (выключено по умолчанию)
1. Проверить новый код и точный CI, отдельно согласовать релиз. Не запускать
   SQL автоматически в приложении.
2. Выполнить под прежним ограниченным оператором PostgreSQL 17 только
   `docs/sql/wokker-vendor-observation-transport.sql`. Транзакция создаёт
   две отдельные таблицы с FORCE RLS, без изменения старых таблиц.
   Сначала развернуть совместимый код с выключенными флагами; он
   проверяет либо исходные 19 таблиц, либо все 21 после установки.
3. Сверить ID действующего суперадмина в обоих модулях, актуальную ревизию
   подтверждённой темы и ревизию полного реестра Vendor. Не копировать
   Telegram-токен из сервера. Создать новый случайный 32-байтовый токен
   base64url без padding (43 символа), его SHA-256 сохранить только в
   серверном секрете `WOKKER_VENDOR_OBSERVATION_TOKEN_SHA256`, независимый
   32-байтовый HMAC-ключ hex в `WOKKER_VENDOR_OBSERVATION_HMAC_KEY`.
   Получателю токена не виден Telegram chat/topic; на клиенте токен вводится
   через getpass, не сохраняется и не передается в Яндекс.
4. Отдельно указать UUID `WOKKER_VENDOR_OBSERVATION_GENERATION`,
   `WOKKER_VENDOR_OBSERVATION_BINDING` и `WOKKER_VENDOR_OBSERVATION_MAPPING`.
   Последние два — проверенные текущие ревизии именно этой темы и реестра.
   `WOKKER_VENDOR_OBSERVATION_ENABLED=1` и
   `WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED=1` только после подтверждения
   разрешённости постоянного чтения. Отправка `WOKKER_VENDOR_OBSERVATION_SEND`
   первоначально выключена. Старый Vendor ID-поток должен быть выключен.
5. Интерактивный оператор: передать действующий manifest, открыть обычный
   браузер и войти вручную; `--permit-rendered-read --server-submit`.
   Первый полный снимок — тихая база. Новые строки формируют отдельную
   серверную очередь. При разрешённой отправке отдельным запуском
   включить флаг SEND и добавить `--server-dispatch` к тому же вызову.
   `--watch --max-cycles 12` — ограниченная диагностическая сессия;
   это не подтверждение круглосуточного режима. Если сервер перестал
   принимать данные, клиент остановится; не переигрывает отправки.
6. Проверить новое поступившее событие в согласованной теме. Сервер
   проверяет актуальные права, тему, реестр, свежесть, выбранные категории
   и отсутствие конфликта. До вызова Telegram атомарно фиксирует попытку.
   Потерянное подтверждение и перезапуск не создают повтор. Номер заказа
   не равен идентификатору отзыва. Старые оценки/изменения/повторное появление
   не рассылаются. Номер заказа удаляется после попытки или подавления.
   Хеши остаются для защиты от повторов; предел 200000, при исчерпании
   остановка. Никаких искусственных рейтингов или жалоб.

При смене темы, реестра, ключа или поколения система останавливается.
Повторное включение требует отдельно проверенной миграции состояния,
с сохранением старых хешей; не удалять историю для ускорения. Откат:
выключить оба флага enabled/send и остановить клиент, сохранить состояние.
Не откатывать старые релизы после добавления таблиц без совместимой
проверки схемы (старый строгий allowlist не знает о новых таблицах).

## Territory-specific Telegram delivery

The order-observation snapshot remains a complete all-active-restaurant baseline.
For dispatch, the owner must save a concrete territory in the rating schedule
for the exact same Telegram chat and topic. All schedules for this owner and
topic must agree on one non-null territory. The Reviews settings display the
resolved territory and its active restaurant names and link to that setting.
A missing, invalid, empty or conflicting territory fails closed. Collection
mapping and deduplication are not re-created when the territory changes.
New observations outside the current territory are baseline-only and pending
observations outside the scope are suppressed. Both the claim and the
immediately-before-send transaction resolve current restaurant assignments.
This change applies to the order-observation transport; the separate, disabled
verified-review-ID/Maps paths are not enabled or configured by this change.
No new migration, topic, provider credentials or source polling is required.

## Visible guest comments
The snapshot and durable queue do not contain guest text. With sending enabled,
POST /next using the same scoped credential returns at most one current eligible
pending order in the configured territory (or empty). The collector reads the
exact rendered card for that order, verifies restaurant, stars, display day and
the accepted snapshot timestamp, and posts /dispatch with that observation ID,
restaurant, order number, rating, timestamp, and comment (null only for an
explicitly verified no-comment card). An unexpected card layout stops delivery.
The server repeats all territory, freshness and identity checks, HTML-escapes
text, masks likely phone/email/links and limits the comment to 1200 characters.
No comment storage, migration, provider login, reply or duplicate resend is
added. The old empty dispatch request is rejected: an updated collector is
required. Do not retry an uncertain provider response, and do not read text for
other territories just to construct comments. A new review uses one fresh
snapshot and the same visible card; historical ratings already sent are not
resent.
