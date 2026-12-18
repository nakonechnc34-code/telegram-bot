# Internal event boundaries (draft, no source enabled or sender wired)

Authoritative trigger and stable occurrence identity for each category:

| Event | Producer to integrate after review | Occurrence and current audience |
|---|---|---|
| Android release | Verified package/version/digest pin and explicit scoped release adoption | Version, followed by existing update-right check for the signed-in, opted-in device |
| Schedule | New published revision committed by `utils/schedule_repository.publish_day` only, not a save, disabled feature, or draft | Restaurant + day + publication revision; active staff with primary restaurant and assigned active shift manager only. Resolve assignment from Schedule, not the territorial manager or Orders. |
| Restaurant order | Successful shift-manager `procurement_orders` insertion and revision commit, `routes/procurement.py:operation`; no duplicate, draft, finalize or share | Order primary key (or batch + restaurant); current active TU of that restaurant only. |
| News | A genuinely published insert or draft→published change in `routes/content.py`, or actual lazy publication in `routes/core.py:_auto_publish_scheduled` | News ID only; active currently entitled audience, with any restaurant restrictions rechecked just like the normal feed. Lazy publication cannot promise a time of delivery. |
| Medical book | An actual transition to exact expired issue state, from `routes/medbooks.py:_read_medbook_refs` and existing issue rules, no generic invalid state | Opaque episode key scoped internally to the record and expiration instance. Preserve current UTC date/valid-on-expiration semantics. Only active HR with existing medical-book access. No name or medical content on lock screen. |

The supplied outbox SQL is operator-applied only, and none of its source flags are set.
Schedule (`WOKKER_NOTIFICATION_OUTBOX_SCHEDULE`), Orders (`..._ORDERS`) and News
(`..._NEWS`) contain transactional staging hooks. Medical books (`..._MEDBOOKS`) has
an internal, bounded scanner entry point but no scheduler. Its first snapshot is a
silent baseline; only subsequent false→true expired transitions are staged. The
episode reference key is HMAC-derived with an operator-held 256-bit secret, not an
employee ID. There is no scheduled outbox consumer. The synthetic dispatcher checks source, recipient and opted-in session at claim and again at send; the Android notification carries no identifier or URL. A work-tap retrieves only current eligible content via an authenticated same-origin read. The separately disabled work opt-in pilot is controlled by WOKKER_WORK_PUSH_ENABLED and WOKKER_WORK_PUSH_LOGINS. For the first owner-only real test, retain the existing APK signing key, use a higher versionCode, and enroll the approved single login only. A source must
enqueue in the same commit, never from an HTTP view or a draft-save call.
Dispatch must re-resolve domain object, current audience, device opt-in and
role before a stable per-account claim; transport has no authority to open
a section. Validate permissions again on in-app route. No external URL or
sensitive data in payload, lock screen or transport logs. No iPhone transport
yet: a future iPhone PWA subscription should be a separate provider adapter to
the same policy/outbox, with device-specific capability checks.

Before enabling Schedule/Orders/News/Medbooks, prove each repository trigger,
disabled modules' behavior, dedup/rollback with real PostgreSQL, exact audience
including lost access, and local navigation to a currently authorized section.
Local selector fixtures are not a production audience lookup.

## Сотрудники вне пилота
`WOKKER_WORK_PUSH_STAFF_DELIVERY=1` переключает только чтение в Android
на штатную очередь. По умолчанию выключено. Настройка не включает отправщик,
не заменяет доступ к приложению и не расширяет права на исходные разделы.
Маршрут принимает только события расписания, заказов и новостей со статусом
`sending` и действующим сроком обработки либо `accepted`. Нужны действующий
вход, зарегистрированный Android версии 12+ и согласие на рабочие уведомления.
При включении нет перехода на пилот в случае отказа. Медкнижки не включены.

### Штатный отправщик общесетевых новостей (подготовка к выпуску)
Этот режим не посылает расписание, заказы, локальные новости, медкнижки и OTA.
Получатели: активные сотрудники с точной должностью из перечня SQL, действующим
входом и одним зарегистрированным Android с согласием. Варианты должностей
вне списка пока не получают пуши. При нескольких устройствах получатель
пропускается. Ранее опубликованные новости не попадают в отправку.

1. На восстановленной копии проверьте наличие таблиц outbox, claim, delivery и
   supervisor из черновых миграций, затем `docs/sql/wokker-push-news-runtime.sql`.
   Перед установкой нужны две отдельные роли: `wokker_push_news_definer` (NOLOGIN)
   и `wokker_push_news_sender` (LOGIN, без членства в роли владельца или иных
   широких ролях). Обычного доступа отправщика к таблицам быть не должно.
2. По отдельному подтверждению выпуска сохраните выделенный DSN и секрет Firebase
   только в защищённых настройках сервера. Не используйте основной DSN, не
   передавайте секреты в чат. Пулы и отправка по умолчанию выключены.
3. Только для запуска новостей устанавливаются
   `WOKKER_WORK_NOTIFICATION_RUNTIME_NEWS=1`, `WOKKER_WORK_PUSH_STAFF_DELIVERY=1`,
   `WOKKER_NOTIFICATION_OUTBOX_NEWS=1` и существующие стартовые предохранители
   (`WOKKER_WORK_NOTIFICATION_STARTUP`, `WOKKER_WORK_NOTIFICATION_SUPERVISOR`,
   `WOKKER_WORK_NOTIFICATION_MANUAL_BATCH`, `WOKKER_FCM_WORK_SENDER_ENABLED`,
   `WOKKER_FCM_DIRECT_KEY_ENABLED`). Укажите отдельное имя базы в
   `WOKKER_WORK_NOTIFICATION_DATABASE_NAME`. Другие источники остаются выключены.
   Оператор отдельно задаёт дату начала в `wokker_push_runtime.news_settings`;
   пустая таблица означает OFF. Для остановки отключите флаг запуска и удалите
   запись запуска; уже переданное Firebase сообщение не отзывается.
4. После подтверждённого COMMIT обращение к Firebase может произойти один раз.
   Неопределённый ответ или истёкшая попытка не повторяются, в том числе после
   рестарта. Состояние accepted означает только ответ Firebase, не получение
   на телефоне.
