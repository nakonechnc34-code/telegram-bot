# Стоп-листы: durable outbox, OFF synthetic rehearsal

Отдельный stacked draft поверх объединённого OFF кандидата. `WOKKER_STOPLIST_OUTBOX_FIXTURE` OFF по умолчанию. Только изолированная локальная база `stoplists_outbox_test`, пользователь `stoplists_fixture`, host 127.0.0.1 и явный port 5432; проверяется DB identity в транзакции. SQL draft не применяется при старте, не подключён к app.py, нет runtime scheduler/worker registration, внешнего сетевого клиента, токенов, реального Telegram/iiko и отправки. Диспетчер принимает только конкретный ScriptedMockSender, receipt только `mock:<32 hex>`.

Отдельные плановые режимы:
- Мгновенные события: только проверенные переходы #813/815 с точным catalog label; route scope + explicit fixture grant exact chat/topic. Unique ledger per recipient and transition identity резервируется атомарно вместе с outbox, overlapping batches не повторяют уже записанные позиции. Точный одинаковый получатель/событие не отправляется повторно, даже если исходный outbox uncertain; другой topic — отдельный маршрут.
- Сводка: одна planned slot per route + календарная дата МСК, unique recipient + route/day. Время/ревизия не повторяют дневную сводку. Stale/missing точки отдельно ⚠️, не «без стопов». Formatter не обрезает >4096; пакетирование ещё требует отдельного решения, длинный payload не резервируется и не исчезает.

CAS claim: ready → claimed с уникальным token/lease, FOR UPDATE SKIP LOCKED; один победитель. Accepted исключительно с mock receipt → sent; доказанное mock-not-sent → ready максимум 3 попытки, затем failed. Неизвестный ответ/исключение/невалидный receipt → uncertain, без повторного send. Истёкший claim → uncertain (даже если неясно, дошло ли); late completion не переопределяет quarantine. Duplicate receipt не принимается. Ошибка commit после mock side-effect оставляет durable claimed, recovery quarantines. Rollback не оставляет частичную reservation.

В production требуется отдельно: подтверждённый source scope/Cloud permissions, live shared account admission, mapping groups and freshness, explicit verified chat/topic recipient consent, app role ACL/RLS and SQL review, durable verified provider receipt, explicit recovery/operator workflow, scheduler startup/ownership, packet policy, controlled one-point pilot. Эта лаборатория не является разрешением на запуск реального Telegram или iiko.

## Единый OFF кандидат

Черновик #818 теперь нацелен на main только для единой проверки всех изменений #810/#813/#815/#814 и лаборатории outbox. Это изменение документации, не активация/развёртывание. Предыдущий #814 не выпускается отдельно; только новое точное полное CI может подтвердить объединённый черновик.
