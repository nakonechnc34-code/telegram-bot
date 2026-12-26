# Read-only аудит Zero Downtime Deploy (main после №632)

Официально [singleton и zeroDowntime](https://docs.amvera.ru/applications/configuration/config-additional-settings.html) взаимоисключающие. Первый завершает старую реплику до новой; второй уменьшает окно простоя, но не гарантирует ноль. [Сборка](https://docs.amvera.ru/applications/build.html) уже позволяет старым запущенным репликам продолжать работу. Текущий `amvera.yaml`: singleton true, zeroDowntime false. Не меняется.

## Фоновые задачи: фактические механизмы

| Источник | Наблюдение в коде | Осталось доказать до двух реплик |
| --- | --- | --- |
| CONTROL schedule | [schedule_worker](../routes/control.py): транзакционная выборка FOR UPDATE SKIP LOCKED, ON CONFLICT | Два поколения, восстановление после завершения перед commit, отсутствие двойного создания |
| CONTROL SMTP | [claim/process_one](../routes/control_email.py): durable sending, SKIP LOCKED, unknown при прерванной доставке | Незавершённый SMTP/PDF и cancellation, отсутствие повторов при смене кода |
| Sales Telegram | [worker](../utils/sales_telegram_schedule.py): DB durable claim ON CONFLICT, revision check | Два поколения расписания/границы периода, реальный drain без повторов |
| Telegram reminders | [worker](../utils/telegram_group_reminders.py): DB claim и revision/owner | Переключение времени/старого поколения, завершение отправки |
| Яндекс ratings | [worker](../routes/yandex_ratings.py): advisory txn locks и durable claim уникального target/date | Совместимость старой и новой схемы/binding, пропущенная отправка при неопределённом ответе |
| Vendor alerts | [claim/finish](../utils/vendor_review_worker.py): durable попытка, блокировки/повторная проверка, no retry | Два поколения и безопасное переключение/остановка; автономный Vendor source отдельно не готов |
| iiko Sales | [worker](../utils/iiko_sales_worker.py): per-point DB lease, attempt fencing, update row lock, однако pacer/concurrency частично process-local | Общий provider rate/concurrency budget между репликами и всеми iiko consumers |
| iiko rating | [worker](../utils/iiko_rating_worker.py): singleton DB lease, next_attempt, attempt fencing | Совместность с Sales/attendance и provider pacing |
| iiko roster | [network warm context](../routes/schedule_iiko_network.py): DB shared operation budget при opt-in, local gate/cache также в процессе | Убедиться, что каждый foreground/background путь использует общий бюджет и старые/новые версии совместимы |
| FCM/Apple Web Push | [startup](../utils/wokker_notification_startup.py), [schedule](../utils/wokker_notification_schedule_startup.py), [iOS](../utils/wokker_notification_ios_runtime.py), [batch](../utils/wokker_notification_batch.py): DB claims/finish, bounded in-flight; реализации legacy/opt-in отличаются | Все активные/старые режимы, provider cancellation, schema compatibility и fencing перед передачей leader |
| One-shot диагностики | Vendor/Web Core/employee-password используют reservation marker на /data; другие FCM/news preflights имеют собственные режимы/DB checks | Файловое общее хранилище и one-shot atomic reservation при двух репликах; различать marker и terminal, не повторять реальную отправку |
| Startup proof/health | [app.py](../app.py): proof observation, migrations, workers и cleanup contexts запускаются в каждой реплике | Общее ownership/fencing для side effects, health/readiness и порядок draining |

Это механизмы защиты отдельных операций, не доказательство полной совместимости версий. Не проводить действия в реальных очередях ради проверки.

## Блокеры

1. Startup migrations используют общий pg_advisory_xact_lock для **других миграторов**, но не доказывают совместимость со старой версией API/worker; есть операции DROP/CREATE индексов и DDL, которые могут блокировать старую реплику. Нужна expand/contract схема, проверка rollback и lock timeout, отдельная миграция до переключения.
2. `/api/health` сообщает database/status в JSON, но HTTP 200 и при degraded; Docker curl -f не является строгой readiness. Нужен отдельный readiness по БД/совместимой схеме/готовности listener, проверка Amvera probes без избыточной нагрузки.
3. `main()` отменяет tasks в finally, но в исходнике не подтверждён явный SIGTERM handler/draining timeout, при выключении возможны незавершённые provider I/O. Требуется контролируемая остановка приёма новых работ, анализ in-flight/unknown и повторный startup без повторов.
4. Не доказана безопасная одновременная работа с mounted /data (uploads/OTA/markers), лимитами и разными версиями API. Требуется испытание в двух контейнерах с отдельным synthetic PostgreSQL и shared file volume, без сторонних отправок. Амвера может создавать временные реплики/затраты — подтвердить инфраструктурные условия до пилота.

## Следующий отдельный этап

Сначала автоматизированный dual-version test на изолированной сети: давать одно и то же событие двум поколениям, проверять claims, lease expiry/fencing, source pacing, старые-с-новой миграции, failover и запрет дублей, чтение/OTA и readiness при ошибке DB. Затем отдельный узкий PR координации/drain/readiness для конкретных подтверждённых пробелов. Только после точного зелёного CI, согласования staging и измерения фактического окна переключения можно рассмотреть zeroDowntime. Смена singleton/zeroDowntime и production не выполнялись.
