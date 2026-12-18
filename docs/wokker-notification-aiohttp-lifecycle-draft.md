# Lifecycle handoff (not wired)

The current Amvera configuration runs `python app.py`. The app creates an
aiohttp AppRunner and starts existing asynchronous tasks in `main`. Neither
source proves a one-replica production deployment. Startup must depend on the
existing cross-replica durable generation lease, never on a task marker alone.

This cleanup context is not registered. Before doing so adapt the synchronous
psycopg notification code to an asynchronous DB implementation, or an isolated
operator-managed process with a verified hard stop and shutdown lease handling.
Calling psycopg from the aiohttp event loop could block every user request.
`asyncio.to_thread` alone cannot stop a blocking DB/network operation when
cleanup cancels its awaiter. Do not copy the disposable test connection or
simulate cancellation as a successful production shutdown.

The production admission adapter must validate the exact applied schema,
constraints and indexed plans on the approved runtime database, then bind
source flags, expected Firebase project and configured sender, and make no
credentials/provider request while off. No context should be installed until
these steps and timeout/cancellation tests for the actual adapter are reviewed.
The approved operator must separately confirm backup/restore and a real
single consenting handset before any live sender gate is enabled. Medbooks are
not admitted by this worker; no rescheduling or production edits are part of
this draft.

## Подключение запуска без включения отправки

`app.py` регистрирует контекст запуска, но не передаёт ему подтверждённый
адаптер допуска. Поэтому даже при заполненных переменных он не открывает
отдельный пул PostgreSQL и не запрашивает токен Firebase. Пул приложения
не используется как запасной.

Остаётся отдельный блокер прав PostgreSQL: текущий async-обработчик
блокирует строки `users`, `web_sessions` и устройств через `FOR SHARE`.
Одних прав SELECT для этого недостаточно. Не выдавать отправщику права
изменения рабочих таблиц и не убирать блокировки ради старта. Сначала
подключить узкий интерфейс блокировки и выдачи токена, ограниченный
конкретной попыткой доставки, и проверить его под отдельной учётной
записью на изолированной копии схемы. Синтетическая проверка ограниченных
прав не устанавливает такой интерфейс в рабочую БД.

До включения отдельно сверить структуру и индексы очереди, провести
проверку с поддельным провайдером и затем согласовать одну реальную
доставку на Android. Миграции и конфигурацию рабочего сервера этот
коммит не меняет.

## Проверка прав перед допуском

`audit_notification_role` читает только системный каталог PostgreSQL и
возвращает шесть булевых результатов: ожидаемая роль и база, отсутствие
расширенных привилегий роли, наличие таблиц, отсутствие права записи
вне очереди, отсутствие прямой записи в очередь и прямого чтения
аккаунтов, сессий и устройств.
Это предварительная проверка, не допуск на запуск. Она не читает данные
сотрудников, не создаёт роли, не меняет права и не запрашивает Firebase.

Для рабочего допуска нужен атомарный переход из заявки в отправку:
сверить срок сессии, согласие и актуальную область доступа сотрудника,
заблокировать текущий источник события и выдать только токен уведомлений
для конкретной попытки. Права на прямое чтение сессий и на ручной перевод
заявок в состояние отправки при этом не выдаются. При повторной попытке
не разрешать повтор неизвестного результата. Отдельно проверить отмену
заказа, снятие новости и публикацию новой версии расписания до отправки.

## Синтетическая репетиция первой доставки

`wokker-notification-single-news-draft.sql` ограничивает попытку одной
общей опубликованной новостью, одной активной учётной записью из узкого
списка должностей и одним заранее выбранным устройством Android со сборкой Wokker 12 или новее, с действующей сессией и согласием. Разрешение
владелец базы создаёт отдельно; само оно не создаётся. Отправщик не получает
токен входа или прямой доступ к таблицам. Тест использует только отдельную
схему CI. Функции не зарегистрированы в рабочем запуске.

Перед реальным тестом отдельно проверить владельца функций и права,
выключение предыдущего обработчика, целевую учётную запись и устройство,
а также согласовать одну отправку. Один пилот не открывает рассылку для
всех, новости по ресторану, расписание, заказы или медкнижки. В первые
15 минут разрешение можно отозвать удалением до его захвата; после
подтверждённого захвата нейтральное уведомление может быть уже в пути.
При сбое после захвата запись не возвращается в очередь; возможную
недоставку расследуют, но не повторяют автоматически.
