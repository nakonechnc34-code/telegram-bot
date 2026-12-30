# VPS: независимые фоновые процессы отзывов, рейтингов и стоп-листов (OFF)

Не разворачивать и не включать этим PR. Вход сотрудников остаётся на оригинальном
портале wokkerusers.ru. Все административные HTTP-маршруты остаются за центральной
авторизацией. Фоновые процессы не создают открытых HTTP-портов и не запускают
app.py, миграции, Sales, табель или другие процессы. Разделить образы и перезапуски,
а не копировать монолит.

## Что уже есть на main 65f2deff

- Vendor (доставка/еда): отдельный разрешённый reader
  scripts/vendor_periodic_reader.py (VPS #751 и последующие узкие исходные
  кандидаты; не заменять установленный manifest без согласования), приём
  защищённого snapshot через существующий mTLS-контур, отдельно
  python -m scripts.vendor_worker. Последний использует canonical ledger, epoch,
  witness-role и единый PG advisory lock; external подавляет inline обычного
  intake. #857 сохраняет неизвестный исход без подмены receipt и без повтора.
  Отдельный процесс reader не должен использовать Telegram или общий APP DSN.
- Прямые отзывы/жалобы и 5 звёзд: utils/vendor_review_worker.py; отдельный
  legacy worker сейчас стартует в app.py. Его claim записывает attempted
  до отправки, возвращается только точный receipt, attempted не выбирается
  повторно. Нельзя просто запускать вторую копию в контейнере.
- Рейтинги Яндекс Карт/доставки: routes/yandex_ratings.py worker сейчас
  стартует из app.py. Сохраняет уникальный слот отчёта, revision, receipt и
  attempted. utils/yandex_review_digest.py сохраняет отдельный дневной
  дайджест; существующие МСК дни/время/темы и фильтры, жалобы 1–3, обычные 4,
  похвалы 5 не переписывать и не импортировать старую историю повторно.
  Текущие роли/разрешения источника и авторизованный браузерный reader не
  считаются взаимозаменяемыми. Не использовать непроверенный Maps API.
- Stop-list: #861 — read-only квалификация v2, не доказательство POS freshness;
  #893 — только direct TLS scoped plan persistence. Реальный источник,
  право send и durable production outbox не подключены. Синтетический
  MultiRouteScheduler имеет 5-минутный poll claim, общий snapshot/route
  fanout, транзакционную публикацию, ключи переходов, дневной slot,
  quarantine и mock receipt. Никаких отдельных iiko запросов из каждой точки
  или из dispatch. Неподтверждённое состояние не превращается в «без стопов».

## Развёртывание после независимого подтверждения

На том же VPS, отдельные services: vendor-reader, vendor-intake,
review-alerts, ratings-schedules, stoplists. Нормальный вход и доступ только
через портал, приватный mTLS/PG; отдельные UID/секреты/образы/restart policy,
непривилегированные контейнеры, read-only rootfs, никаких host ports или
Docker socket. Начальные лимиты для измерения (не production sizing):
reader 0.6 CPU/768 MiB; intake 0.25 CPU/256 MiB; alerts 0.15 CPU/192 MiB;
ratings 0.25 CPU/256 MiB; stoplists 0.2 CPU/256 MiB. Совокупно 1.45 CPU,
1728 MiB; только после общей проверки 4 CPU/8 GB с порталом, PG и iiko.
Не переносить браузерный профиль/ключи до отдельной проверки.

1. Перенести canonical state/constraints с сохранением roles/ACL/RLS, baseline,
   last good, exact receipt/attempted, day-slot, scope и revision. Нет replay
   прошлых дат, нет повторов при неизвестном результате; не превращать
   source ACK в Telegram receipt. Все настройки сохраняются по реальным ID,
   не из тестовой фикстуры, часовой пояс Москва.
2. Исполнить существующий docs/vendor-worker-external.md: OFF, подтверждённая
   primary witness role, dedicated Yandex DB, current owner/epoch and grant,
   verified live fence; отключить старые источники и sender paths до одного
   активного нового процесса. Source health monitor сейчас тоже в app.py,
   его нужно выделить/перевести на проверяемый durable heartbeat.
3. Для legacy review-alert/ratings-schedules требуется точный общий
   admission/fence для старого inline и нового процесса, ограниченные
   DB/Telegram scopes; отдельный флаг внешнего режима и совместимые версии.
   Не полагаться только на PID или Compose replica count. До этого HOLD.
4. Stoplists: общий iiko collector публикует один immutable, scope-verified
   stop-list snapshot; точная Cloud permission, terminal mapping, POS freshness,
   shared admission budget, dictionary and scope revisions проверяются до
   использования. Потребитель подписывается/читает durable snapshot, одна
   транзакция baseline + transitions + per-recipient outbox, lease+epoch,
   уникальная дневная сводка; снятие только по подтверждённому состоянию.
   Перед любой отправкой повторная проверка текущего получателя и разрешения.
   Нужны отдельно одобренные роли production, RLS/grants, provider/receipt,
   operator cutover; старые неподтверждённые записи не replay.
   python -m scripts.stoplists_worker выдаёт OFF (0) или HOLD (78),
   даже когда external задан. Это зарезервированная точка входа, не
   утверждение готовности live-worker.
5. Health: отдельно process alive / readiness / source freshness / delivery
   confirmed / uncertain count; фиксированные aggregate codes, без токенов,
   номеров заказов/чатов или PII. Отсутствие свежести, права и lease → HOLD,
   не live. Vendor heartbeat использует existing owner_status. Stoplists
   entrypoint сообщает ready=false; fixture отдельно проверяет durable state.
   Health-check не должен выполнять внешние provider calls.

Acceptance на isolated PG/HTTPS: новые доставленные complaints/fives, точный
scheduled ratings слот, stop/removal и daily summary; обновление одного
образа во время активных соседних workers; kill после claim и до/после
receipt; известный успешный receipt сохраняется, unknown не повторяется;
нет пропущенных подтверждённых новых событий, нет старого replay;
неверные role/epoch/route запрещены. Только один авторизованный collector,
никаких новых HTTP login. Затем измерить CPU/RAM и реальное состояние при
остановке Sales на новом VPS. До этого не утверждать готовность миграции.

Этот PR добавляет фактический stop-list entrypoint OFF/HOLD и synthetic
cross-process fixture: два route из одного bounded batch, независимые
dispatch processes, kill после mock receipt перед durable commit,
restart/quarantine/recheck, receipt remains exact, другой route untouched,
перезапуск существующего Vendor entrypoint OFF. Это не live portal restart,
не production role, не Telegram/iiko integration и не proof of live
scheduled ratings. Existing app.py, #930 portal/compose, DB и Amvera
не изменены.
