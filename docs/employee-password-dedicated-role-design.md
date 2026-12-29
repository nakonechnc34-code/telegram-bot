# Кампания смены паролей: изолированная роль (проект, OFF)

**Не инструкция production-установки.** Ниже граница следующего этапа разработки и
репетиция только disposable PG16/17. Не менять `DATABASE_URL`, роли, grants,
пароли, сессии, флаги, данные и схемы production по этому файлу. Не копировать
боевые данные. Нужны отдельно согласованные окно, подтверждённое восстановление,
физический пилот и точный релиз.

## Фактический блокер (28 декабря, main ddf09fc1)

Одноразовый app-pool preflight в выпущенном №762 вернул `blocked_role`: sync/async
идентичность и каталог совпали, роль non-super, но BYPASSRLS, CREATEROLE,
CREATEDB и REPLICATION. 4 таблицы первого входа отсутствуют, существующие
users, 4 session stores и admin_audit принадлежат одной BYPASSRLS-роли.
Metadata-only отдельная проверка: 7 известных legacy dependencies, включая
restaurants, обычные таблицы, 0 RLS/policies, необходимые auth columns присутствуют.
У users три пользовательских триггера; password_hash-only UPDATE запускает
control_session_revoke_user_change (обычный invoker, удаляет control_sessions).
Иные триггеры на user creation/login/position/permissions не относятся к
password-only UPDATE. Схема public даёт PUBLIC USAGE, но нет PUBLIC CREATE
и PUBLIC ACL на таблицы и последовательности. Эти наблюдения не доказывают
полную будущую совместимость после изменения роли или отсутствия privilege drift.

## Выбор: отдельные sync + async auth pools, а не глобальный DB_URL

Глобальная смена production DB_URL затронула бы все legacy функции, DDL
старта и восстановление каждого модуля; конкретной проверенной матрицы прав
для всех функций пока нет. Не делать её как условие одной кампании.
Отдельный password/campaign DSN с независимой non-super, non-BYPASSRLS,
NOCREATEROLE, NOCREATEDB, NOREPLICATION ролью и без membership в legacy,
Data API или elevated roles может ограничить **новый** контур. Специально
допущенный оператор создаёт ровно четыре канонические таблицы под feature
owner в подтверждённой схеме; право CREATE schema и REFERENCES users.user_id
нужно лишь для установки, после проверки отзывается. У runtime остаётся
USAGE, права на собственные 4 таблицы и только требуемые legacy DML/columns.
Никаких общих grants, role inheritance, смены owner legacy таблиц, ALTER
DEFAULT PRIVILEGES или SECURITY DEFINER. Не давать постоянной legacy
app credential membership/SET ROLE в feature owner. Если отдельного
подходящего provisioning/operator credential нет — STOP; не расширять app.

В этой конструкции feature role владеет 4 таблицами (fail-closed guard
опирается на полную RLS видимость владельца), значит может их DDL: это
осознанное ограничение, а не заявка на максимальную изоляцию. Изолированная
от владельца DML-роль потребовала бы иной проверенной модели RLS и изменения
`row_security_active` guard; не делать молча. Изоляция также не устраняет
риски уже привилегированного legacy DB_URL, владеющего users/password_hash.
Общесистемное уменьшение привилегий — отдельный этап с полным workload audit.

## Фаза 1: только кампания существующих активных сотрудников

В будущем проекте выделить dedicated auth pools (sync и async) с отдельной
конфигурацией и проверкой каждой реальной runtime identity. Пока флаги OFF
старые pools не меняются. При включённой кампании не допускается тихий
fallback на старый привилегированный DB_URL, даже при недоступности
выделенного пула. Ошибка preflight/lease/role/state — контролируемый отказ
в выдаче новых сессий; продумать отдельно проверенный emergency доступ
суперадмина и полностью согласованный откат до массового запуска.

Все следующие **выдачи сессии**, а не обычные чтения сессии, должны
использовать выделенный pool, сохраняя блокировку `users` row, повторное
сравнение пароля и campaign membership и INSERT сессии **на том же conn
в той же transaction**:

| Зона | Точный код | Направление |
| --- | --- | --- |
| Web/legacy admin | utils/auth_helpers.py::_sync_create_session | sync |
| Portal/iPhone | routes/portal_session.py::_sync_rotate_portal_session | sync |
| Native Android | routes/wokker_native.py::_sync_issue_native | sync |
| Табель | routes/timesheet.py::_sync_timesheet_create | sync |
| Sales | routes/sales.py::sales_login | async |
| Control legacy | routes/control.py::login | async |
| Control guest | routes/control.py::issue_portal_guest_session | async |

Перенести `campaign_required`, `activate_campaign` и browser challenge
issue/available/cancel/complete на ту же feature role. Предварительное
чтение аккаунта и shared login limiter остаются в legacy для сохранения
существующей схемы; окончательное решение о выдаче всегда под той же
users lock. Не делать pending lookup в другой transaction/connection:
иначе исчезает существующая гарантия сериализации. После смены атомарно
UPDATE password_hash, complete member, revoke 4 stores, browser issue
новой web session. Права/guest, повторы/expiry и исключение superadmin/fired
должны остаться прежними. Начало кампании не отзывает существующие
сессии до смены пароля — текущий договорённый сценарий следующего входа.

### Минимальная ACL фазы 1 (review matrix, не команды)

| Legacy object | Допуск выделенной роли | Запрет |
| --- | --- | --- |
| users | SELECT только user_id,login,password_hash,is_fired,is_super_admin,is_admin,position,permissions,restaurant_key; UPDATE только password_hash | SELECT *, прочие поля (PII), INSERT/DELETE, table-level UPDATE, TRUNCATE, MAINTAIN, изменение схемы |
| web_sessions | SELECT/INSERT только token,user_id,last_used_at; DELETE | прочие операции; UPDATE не требуется в фазе 1 |
| sales_sessions / timesheet_sessions | SELECT/INSERT token_hash,user_id; DELETE | прочие операции |
| control_sessions | SELECT/INSERT token_hash,user_id,client_kind; DELETE (включая существующий invoker trigger) | прочие операции |
| admin_audit / restaurants / все иные legacy | нет новых прав в фазе 1 | нет blanket SELECT/DML/CREATE |

Control дважды использует SELECT * under lock; требуется точная проекция
полей выше и regression всех role decisions до переключения. Existing
`preflight_four_tables.sql` требует table-level users SELECT и admin_audit
INSERT; в фазе 1 это намеренно **недоступно**. Не расширять ACL ради зелёного
preflight. Понадобится отдельная exact-column проверка эффектов обоих pools,
отсутствия лишних column/table/sequence/function privileges, идентичности и
схемы, RLS visibility, role attributes, owner и memberships. Проверять
триггеры/FK/defaults и отсутствие drift. Убедиться, что ни прямые, ни
динамические SQL entrypoints не обходят dedicated pool при campaign ON.

### Одноразовый старт когорты не выполняется runtime role

PG17 row lock `FOR UPDATE` работает с UPDATE одной колонки; сильный
`LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE` требует **табличного**
UPDATE/DELETE/TRUNCATE/MAINTAIN. Не выдавать эти права feature runtime.
Отдельный подтверждённый оператор в одной transaction получает lock под
существующим законным владельцем users, затем с подтверждённой процедурой
операторского переключения на feature owner продолжает **точные**
проверки start.sql и INSERT marker/members; lock сохраняется до COMMIT.
Нельзя выполнять два разных соединения или изменять пароль/существующие
сессии при старте. Нужна реализация operator-only обёртки и полный fail-closed
preflight/rollback, не запускать готовый старый start.sql как есть под
ограниченной ролью. Изолированный тест использует provisioning superuser
исключительно для SET ROLE; это не подтверждает наличие независимого
production operator или разрешение на роль.

Официальные требования PostgreSQL 17: [LOCK](https://www.postgresql.org/docs/17/sql-lock.html),
[SELECT](https://www.postgresql.org/docs/17/sql-select.html),
[UPDATE](https://www.postgresql.org/docs/17/sql-update.html).

## Фаза 2: отдельно индивидуальный first-login / сброс

Пока `FIRST_LOGIN` и `DELEGATED_RESETS` OFF. Текущий `_sync_create_user`
при временном пароле вставляет нового пользователя, ticket и audit одной
transaction, делает RETURNING *, затрагивает users sequence, другие поля
и триггеры. Это не минимальная ACL фазы 1. Не переводить часть INSERT
на другой pool, не создавать PENDING_PASSWORD без ticket. Для фазы 2
проектировать отдельную scoped выдачу, ограниченную проекцию результата
и доказать trigger paths, sequence privileges и FK. Делегированный reset
проверяет restaurant scope посредством FOR SHARE (требуется UPDATE хоть
одной kolонки restaurants); не выдавать UPDATE restaurants лишь ради lock.
Суперадминский reset отдельно требует SELECT actor/target auth fields,
FOR SHARE web_sessions (минимальное UPDATE last_used_at), INSERT конкретных
admin_audit columns и USAGE только audit sequence. Делегированный вариант
требует узкого отдельного дизайна блокировок и проверки прав. Все
сбросы по-прежнему исключают superadmin, проверяют actor и target под lock,
ревокируют прежние сессии и не повторяют неопределённое действие.

## Проверки и следующий этап

`tests/test_portal_employee_schema_install.py::test_campaign_dedicated_role_boundary_without_global_role_switch`
упражняет изолированные роли с неопубликованным credential (NOLOGIN), точную
установку 065/067/068, существующий trigger 022, ограниченные ACL, denied
SELECT *, PII, DDL, legacy/private table writes, отсутствие автоматической
выдачи сессии pending пользователю, сохранение прежней legacy роли и
owner-only 4 tables, operator lock/role switch, actual browser challenge,
legacy completion, sync issuers и async pending/insert shape. Контроль
отзыва DELETE control_sessions демонстрирует атомарное отказ/rollback.
Не тестирует реальный connection selection, production runtime identities,
physical devices, реальный operator, целостность backup и full workload.
Следующий **кодовый** PR: scoped pool initialization/off gate и переключение
всех семи выдач + exact-column preflight/role proof. До этого и после него
campaign OFF, без prod grants и без изменения legacy DB_URL. После
согласованного backup/restore и отдельного staging на синтетической базе
проверить каждую допустимую роль, физические клиенты, сбой пула и безопасный
откат. При отключении кампании не возвращать прежние hashes и не удалять
историю; восстановить доступ только по согласованному индивидуальному пути.
