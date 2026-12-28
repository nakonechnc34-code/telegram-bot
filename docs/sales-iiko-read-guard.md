# DRAFT: взаимное исключение ручной сверки и фонового Sales iiko

**Не включено и не предназначено для выпуска как готовая координация.** SQL
лежит в `docs/sql/wokker-sales-iiko-read-guard.sql`, не в startup migrations.
Нет runtime-вызовов, переменных окружения для включения, новой ручки API,
запросов к iiko, изменений фонового планировщика или рабочих данных.

## Что установлено

На текущем коде background claim использует `sales_iiko_schedule` для lease
конкретной карточки и общего `rate_limited` hold. Ручная `receipt_channel_checks`
в `/api/sales/iiko/source-preview` имеет process-local ограничение UI (60 секунд),
но не резервирует общее окно относительно background. Предварительный SELECT
`running=0` — снимок, не атомарная гарантия. `wokker_iiko_budget` относится
к отдельным roster operations и не резервирует нормальные Sales-запросы.
`provider_error` не является постоянным глобальным запретом: следующая попытка
карточки определяется interval/cooldown; настоящий `rate_limited` защищает
общий лимит. Нельзя считать отсутствие последней ошибки разрешением на новый
вызов, или счётчик ошибки — доказательством конкретного HTTP status.

Наблюдение read-only 27.12.2026: 14:41 МСК — три provider_error с обычным
cooldown 178–179 с, без активных account holds; в 14:43:24 среди 14 активных
карточек provider_error и running исчезли, но следующий due был через ~16 с,
меньше существующего 58-секундного бюджета. Причина конкретных ответов не
подтверждена журналом: возможны outer timeout либо HTTP 500/502/503/504 без
Retry-After; код также допускает иные provider_error с длинным cooldown.
Это доказательство недопустимости неатомарного ручного запуска, не
утверждение о постоянном отказе поставщика.

## Прототип (только синтетическая репетиция)

- Scope заранее отдельно provisioned (точный разрешённый общий account scope),
  никаких неявных UUID, auto-provision или захвата чужого бюджета. Одна
  строка scope блокируется `FOR UPDATE SKIP LOCKED` внутри короткой
  транзакции. При недоступности координации — отказ.
- Background permits совместимы между собой в рамках уже существующего
  максимума 2; foreground permit эксклюзивен. Серийный/обычный режим
  планировщика не меняется. Дополнительная проверка не допускает foreground
  при любом pre-existing `sales_iiko_schedule.state=running` (включая
  просроченный), общем `rate_limited` и действующем account hold.
- Выдача permit подтверждена только после COMMIT. Срок **58 секунд**, как
  существующий бюджет операции; срок никогда не продлевается и не является
  разрешением на takeover. Пересечение границы переводит active permit в
  durable `uncertain`. Timeout, потеря соединения или неизвестный результат
  требуют mark_uncertain; если запись недоступна, активный permit остаётся
  и классифицируется uncertain при следующем допуске. Пока есть uncertain,
  никаких новых grants. Нет автоматического повторения по TTL.
- Завершение допускается только по точному scope/permit/instance и
  доказанному факту `joined` (реальное выполнение остановилось) либо
  `not_started`. `owner_retired` требует отдельного независимого
  подтверждения остановки **конкретного** процесса и транспорта и явного
  разрешения оператора. Это доверенная внутренняя операция, не публичный API.
  Нельзя делать recovery по одному timeout, лизе, перезапуску-запросу или
  health-check. Terminal permit сохраняет consumed token; повтор прежнего
  согласования не превращается в новую сверку. Новая сверка — новое разрешение.
- Account hold и пауза только прочитаны; существующие provider 429,
  Retry-After, интервал, pacing, количество запросов и бюджет должны
  остаться действующими. SQL не добавляет grants/API policies; RLS включён.
  Перед будущим внедрением отдельно проверить фактическую DB-роль и
  минимальные права, согласовать manual migration/provisioning и
  безопасную retention терминальных попыток, не освобождая uncertain.

## Почему runtime пока не готов

`asyncio.wait_for(asyncio.to_thread(fetch),timeout=58)` отменяет ожидание,
**не доказывает**, что блокирующий Python thread и транспорт прекратились.
Нельзя освобождать permit этим событием. Аналогично потеря DB-сессии не
означает завершение provider HTTP. Не существует безопасного автоматического
истечения unknown lease, которое одновременно гарантирует отсутствие
пересечений и восстановление при бесконечно зависшем потоке. Прототип оставляет
verified recovery, а не бесконечно удерживаемую DB-транзакцию: строки и
короткие транзакции не держат соединения во время HTTP. Если proof недоступен,
система правильно остаётся остановленной до подтверждения завершения/остановки
конкретного процесса; blind retry запрещён.

**Следующий проверяемый этап (отдельный PR и согласование):** доказать
ограниченный, supervised lifecycle реального HTTP execution (например,
kill-confirmed worker process либо фактически joined thread и подтверждённая
остановка owner при отказе); связать *все* фоновые и ручные Sales callers
общего аккаунта с тем же permit до первого HTTP, а также согласовать
координацию остальных потребителей этого аккаунта (roster/attendance и
другие operation budgets). Проверить реальную atomic admission против
`sales_iiko_source_preview` и scheduler с гонками, connection loss,
отменой browser request, таймаутами и recovery после доказанной остановки.
Ни одна другая система квот не заменена этим прототипом. Прямая wiring сейчас
дал бы ложную гарантию. Пока этого нет, не выполнять согласованную реальную
сверку на основании очередного краткого `running=0`.

Синтетическая репетиция: `tests/test_sales_iiko_read_guard_postgres.py`,
только изолированная схема тестового PostgreSQL `127.0.0.1/sales_test`,
никаких provider вызовов. Проверяет двухконнекционные гонки до/после commit,
оба фоновых слота, exclusive foreground, rate pause/account hold, просроченный
running, unknown/expiry, exact owner proof, consumed token и отсутствие
public grants. Это доказательство примитива, не работоспособность
невнедрённого production entry point.


## Инвентаризация общего аккаунта (main 3b40201e)

Проверен исходный код на точном SHA; не читали и не выводили реквизиты,
рабочие записи или данные поставщика. Обязательные потребители:

| Точка входа | HTTP / ограничение | Что ещё необходимо |
|---|---|---|
| `app.py:1024–1048` → `utils/iiko_sales_worker.py` | card/legacy worker; outer wait_for/to_thread 58s | permit перед первой авторизацией, не освобождать по отмене await |
| `app.py:1037` → `utils/iiko_rating_worker.py:132` | rating categories через to_thread | включить rating в общий слот, сохранить собственную периодичность |
| `routes/sales.py:292,316,343,369,414,484` | ручные metadata, transport (HEAD), saved OLAP, catalogue, rating preview, cash check | одинаковый admission; transport diagnostic тоже обращается к iiko |
| `routes/sales.py:614,840–892,974–978`, `utils/iiko_sales_resync.py:118–120`, `utils/iiko_sales_check_history.py:205` | resync/gather, карточка/день, attribution, channel checks, metrics, evidence, история | не запускать параллельные внутренние HTTP сверх существующего budget; per-operation proof |
| `routes/schedule_iiko_network.py:105–190,525–570` | roster warm + foreground/cache-miss/week paths, независимый budget | общий scope поверх существующего бюджета, до provider; cache-only не требует HTTP permit |
| `routes/schedule_iiko_refresh_day.py:75–99` | reviewed/effective reader; может использовать тот же аккаунт | классификация по реальной transport config, а не только названию feature |
| `utils/iiko_roster_network.py:330–349`, `utils/iiko_roster_pilot.py:125–155,219–228` | aiohttp async 12s; cancellation закрывает local response, но не доказывает remote processing stopped | cancellation/partial body не освобождает permit |
| `scripts/check_iiko_sales_access.py:376–421` и `utils/iiko_roster_pilot.py:134–145` | общий `WOKKER_IIKO_ACCOUNT_HOLD_ENABLED`, per-request check/report 429, не mutex | тот же scope; не менять/обходить проверку; сохранить Retry-After |
| CLI/one-off scripts и отдельные внешние клиенты | не доказано отсутствие активных вызовов общего аккаунта | inventory deployment/cron/authorized connectors и отдельное подтверждение выведения старых клиентов |

Глобальная полнота инвентаризации развернутых потребителей НЕ доказана:
наличие файлов доказывает только точки входа репозитория, не использование
того же аккаунта внешними процессами. Нужен отдельный operator inventory,
никаких новых сетевых запросов для такого доказательства.

Синхронный транспорт `scripts/check_iiko_sales_access.py:170–325,376–435`
использует TLS validation, socket timeout, pre-send handshake retry и
ограничение тела, но timeout не доказывает прекращение DNS, remote HTTP
processing либо отсутствие запроса после отмены. Join доказывает локальное
завершение, не сам по себе remote completion. Owner retirement требует
независимого доказательства не только остановки процесса/сокета, но и
отсутствия продолжения обработки поставщиком; если это не доказуемо, состояние
остаётся uncertain, а не автоматически освобождается. Не считать kill, restart,
TCP close или истечение локального срока такой гарантией.

## Изолированный supervised synchronous adapter (по умолчанию OFF)

`utils/sales_iiko_supervised_read.py` не импортируется production entry points.
Супервизор допускает ровно один callback после подтверждённого commit,
ограничивает ожидание 58s (включая admission), ждёт реальный thread join,
требует marker полностью полученного HTTP-ответа от доверенного транспорта
(включая сохранение существующего 429/Retry-After hold), и только затем
settles exact permit. Обычная ошибка, неполное тело, отмена, поздний результат,
потерянное подтверждение commit/settlement остаются uncertain. Поток никогда
сам не освобождает permit: поздний успешный HTTP не возобновляет автоматические
попытки. Не подменяет transport, не вызывает iiko, не меняет лимиты. Блокирующий
DB callback сам должен иметь ограниченную transaction/connection timeout;
прототип не гарантирует hard wall-clock при зависшей DB, а его отсутствие
положительного grant не позволяет начать HTTP.

Новое интеграционное покрытие сочетает настоящий синхронный
`http.client.HTTPConnection` только на ephemeral 127.0.0.1 HTTP fixture
без секретов и disposable PostgreSQL guard: полной response body + join,
запрета параллельного admitted worker, timeout/cancel с поздней response,
truncated body, 429/Retry-After без replay, lost grant/settlement, default OFF.
Сетевое доказательство относится только к local fixture. Реальный iiko
transport marker, все provider consumer scopes, bounded DB lifecycle,
deployment inventory и safe cutover всё ещё отсутствуют. Не включать.

## Узкое доказательство существующего parser/transport entry point (OFF)

Добавлен `utils/sales_iiko_preview_witness.py`, который по умолчанию ничего не запускает и не импортирован runtime. Только после durable admission будущий доверенный вызывающий сможет обернуть существующий `preview_channel_checks` и `iiko_request` (не подменённую функцию) в строгий наблюдатель: полный HTTP 200 с единственной Content-Length, точным числом полученных байтов, без неподдерживаемых Transfer-Encoding/Content-Encoding, точная последовательность auth/tree/необязательные columns/три OLAP и результат matched по одной дате. Неизвестный ответ, валидный JSON с незавершённым HTTP, 429 или несовпадение не дают маркер; состояние остаётся uncertain и повтор недопустим. Синтетический HTTP сервер на 127.0.0.1 и disposable PostgreSQL; никакого реального провайдера. Проверка не доказывает фактическое framing iiko, RLS/grants production, внешних consumers или остановку старых процессов. Согласованная реальная проверка не выполнялась. Не включать.


Синхронизация с main 148eb86cd1e524a5d655b9c6754f285fde21ef57: сохранены текущие runtime-файлы main, разрешено только пересечение документации/CI. Добавлена отдельная репетиция PostgreSQL 17 с проверкой реальной версии процесса и прежняя PG16 матрица. Это по-прежнему disposable schema и local HTTP, не проверка полномочий production и не разрешение на реальный provider read.


## Отдельная OFF репетиция общей последовательной паузы fast_all (stacked)

Предыдущий примитив допускает два фоновых слота в незаданной (legacy,
unwired) политике. Это **не** доказательство безопасного overlap normal:
если запись 429 и mark_uncertain потеряли соединение, committed active до
58s ещё допускает второй фоновой слот. Активный normal не сертифицирован.
Первый проверяемый вариант поэтому ограничивает **тот же scope и тот же
permit** одним serial-слотом для всех операций аккаунта и эксклюзивным
preview. Второй gate не создаётся. Старые незаданные OFF сценарии не
изменяются; paced-вызов без точного provisioned policy не допускается,
неизвестный normal fingerprint тоже отказ. Binding хранится в scope и
каждом permit; смешение live policy отказывается. SHA политики публичный
идентификатор фиксированных правил, не credential. Fresh draft SQL лишь
добавляет поля; в production эти таблицы пока отсутствуют. Не запускать DDL.

Фактический main fast_all: `_run_sweep(serial=True)` и process-local
`_StartPacer` с 10s start gap, после первых двух успешных операций 25s/16s,
90s backoff при recovery/error или 3 transient. В этой узкой репетиции
срок до следующего допуска считается от доказанного полного ответа + join
по monotonic observed DB clock, а не от reservation (поток может реально
стартовать позднее). 10/25/16/90 секунд разделяются двумя независимыми
процессами. Это намеренно консервативнее прежнего локального start gap;
не обещает ускорить production, требует отдельного измерения задержки.

Account 429/Retry-After сохраняет одну существующую таблицу
`wokker_iiko_account_hold`: trusted complete response + join c rate_limited
должны атомарно записать hold через существующий `account.record` и только
затем settle exact permit. Минимум 1800s как существующая Sales pause, более
длинный Retry-After (включая indefinite из existing backoff) не уменьшается.
Lock contention, missing account, ошибка записи/commit или отмена не
освобождают serial-slot; при потерянной записи uncertainty даже active
permit уже блокирует другие операции, expiry становится uncertain, не
takeover. Late joined и legacy owner_retired не освобождают paced-unknown;
отдельное подтверждённое operator recovery транспорта/account hold ещё
не реализовано. Exact not_started разрешается только при доказанном
нестарте; повторный token consumed. Не выводить outcome из неполного
ответа, локального timeout, HTTP health или kill без remote proof.

Синтетические проверки используют disposable PG16/17, два подключения,
отдельные Python subprocesses и реальную блокировку/ошибку записи hold.
Проверяются policy mismatch, pre/post-commit exclusion, delayed start
completion-based pacing, restart, recovery/backoff, Retry-After, mixed live
policy, DB write/uncertain mark failure и no takeover. Нет реального
transport, новых provider запросов, изменений существующих roster
периодов/бюджетов/rate-limited rows, runtime wiring, permissions или
Amvera. `supervise_read` остаётся unwired: будущий trusted wrapper должен
передавать точный policy binding/outcome и подтверждённую complete response
из доказанного transport; существующий witness 429 не доказывает
завершение, поэтому ещё не может активировать новый путь.

Производственная инвентаризация всех потребителей общего аккаунта,
exact role/ACL, неподключённые login/POST квоты, old owner retirement,
provider remote completion и actual Amvera routing остаются независимыми
стоп-гейтами. До их прохождения OFF и singleton сохраняются.

## OFF: асинхронный адаптер asyncpg + serial transport

Один связанный scope и policy из той же таблицы, без нового gate и без runtime
импортов. Asyncpg pool передаётся только доверенным внутренним caller после
проверки роли и account scope; OFF по умолчанию, mismatch не открывает БД или
HTTP. Bridge выполняет точные SQL-предикаты существующего sync guard в короткой
транзакции, параметризует запросы, не держит соединение во время HTTP. Допуск
только после подтверждённого commit; один thread, полное trusted response и
действительный join необходимы для settled. Cancellation прекращает ожидание,
не освобождает permit; orchestration retained до mark_uncertain. Late response,
partial content, timeout, lost admit/settlement acknowledgement — unknown/no retry.
При потерянном подтверждении уже совершённого terminal commit тот же token
остаётся consumed. 429 записывает тот же durable hold атомарно с settlement.

Только disposable PG16/17 и local HTTP 127.0.0.1. Реальная роль/ACL, явная
авторизация scope, trusted marker у всех фактических sync/async transport,
полнота deployment inventory, старые процессы, throughput и remote completion
не подтверждены. Никаких production wiring, активации, DDL, вызовов iiko.


## OFF: внутренний central transport interlock и один полный preview

Новый `WOKKER_IIKO_SERIAL_ADMISSION_ENABLED` по умолчанию отсутствует;
отсутствие/пусто/0 сохраняет прежний HTTP без новых DB вызовов. Это **не
рекомендация включить флаг**. При 1 (или неизвестном непустом значении)
известные внутренние transport boundaries блокируют неполный, несвязанный
или неподдерживаемый admission до HTTP; неизвестное значение ничего не
разрешает. Только узкий `SerialAsyncGuard.execute_preview` после commit
точного serial permit связывает scope, owner, token, deadline и thread, с
точным configured WOKKER_IIKO_ACCOUNT_HOLD_SCOPE. Разрешены только auth,
tree, optional columns и ровно три существующих OLAP, без нового маршрута.
Повторная проверка непосредственно перед opener/keepalive write, cancellation
закрывает последующие вызовы; начатый HTTP может ещё закончиться, но unknown
не освобождается. Generic callbacks не получают capability при ON.
Python-private context — внутренняя архитектурная защита, не граница против
произвольного исполнения кода.

| Существующий внутренний путь | OFF | ON кандидат |
| --- | --- | --- |
| `iiko_request` из Sales worker, hourly preview, history/resync, rating, catalogue, saved OLAP, metadata, scripts | прежнее поведение | deny без точного trusted preview; history/resync/rating пока НЕ готовы |
| `_public_transport_result` HEAD, direct keepalive `_ManualHTTPSession.open` | прежнее поведение | HEAD deny; keepalive требует текущий exact step |
| `iiko_roster_pilot._json_post` (включая import в network roster) | прежний aiohttp JSON/429 | deny; native async proof ещё НЕ готов |
| Внешние cron/учётные клиенты, прямой urllib/aiohttp вне известных helpers | неизвестно | не доказано |

Fixture настоящего Sales parser + HTTP body witness и asyncpg serial admission
на disposable PG; 429 в существующем parser — **не complete marker**, сохраняет
existing account hold (в тесте через ту же SQL account.record) и uncertain,
не terminal и не retry. Отдельно в #764 доказан trusted complete 429 marker
и atomic settlement. Таймаут/отмена могут оставлять работу у поставщика,
невозможно вывести remote completion из локального TCP close. Native aiohttp
проверен локально OFF success/429 и ON refusal; его trusted outcome adapter
не реализован. Без полноты внешнего account inventory, роли/ACL, remote
proof для всех runtime consumers и old/new cutover включение запрещено.
Никаких запросов к production iiko, новых схем/ролей, расписаний или слияний.


## Единый пакет выпуска OFF (стек №708 → №763 → №764 → №766)

База: main `838d75b3d3c7b2d7f4bbcc6220e81114f0bf2761` (включает №759).
Точный функциональный HEAD `ff4215f9eb3acf71de77ed711f4ead5d61358569`.
Отдельный сводный PR сохраняет ancestry всех четырёх черновиков; новые
изменения только в этом разделе документации. Сводный дифф проверяется
относительно актуального main; если main меняется, требуется повторная
точная проверка кандидата и CI.

**Готовность к рассмотрению OFF, не к включению.** В этом пакете нет
startup migration, создания/заполнения таблиц, grants, вызова реального iiko,
изменения настроек Amvera, wiring API/worker или изменения расписаний,
частоты, budgets и существующих квот. При отсутствии/0 флага
`WOKKER_IIKO_SERIAL_ADMISSION_ENABLED` существующие sync/async callers
продолжают прежний путь; независимую реальную проверку этого на production
ещё не делали. Не добавлять флаг в production и не выполнять draft DDL
в рамках OFF-релиза.

Перед реальным provider proof/включением нужны отдельные проверяемые условия:

1. Полная актуальная карта всех внутренних **и внешних** клиентов того же
   account scope (включая root scripts, cron и отдельные deployments);
   подтверждённая остановка старых процессов и отсутствие remote in-flight.
2. Отдельно одобренные migration/provisioning и точный effective runtime role,
   search_path, ACL/RLS/owner, общий immutable scope + policy; проверка
   rollback/recovery без удаления uncertain permits.
3. Trusted complete-response/outcome adapters всех реально используемых
   операций. Native aiohttp roster/attendance и непривязанные history/resync,
   rating, metadata, transport HEAD и остальные sync callers намеренно deny
   при ON. Только точный closed-day preview прошёл isolated PG+loopback
   transport rehearsal. Remote completion, реальные HTTP framing/429 и
   latency не подтверждены.
4. Ограниченная, отдельно авторизованная read-only сверка фактического
   источника, сначала одна точка/закрытая дата, без writes, повторов или
   обхода hold; после доказанной полноты — отдельное решение о включении.
   Пока условия не пройдены, OFF/singleton и прежний график сохраняются.

Нельзя воспринимать зелёный изолированный CI или публикацию OFF как
разрешение на обращение к реальному поставщику.
