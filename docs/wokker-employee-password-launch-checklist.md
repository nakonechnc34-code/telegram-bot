# Обязательная смена паролей: контрольный лист запуска и отката

> План для оператора, не команда запуска. Все флаги остаются OFF. Не выполнять
> DDL, резервное копирование, изменение флагов, паролей, сессий или кампании
> без отдельно согласованного действия. Не переносить реальные данные в CI,
> исходники, Library, чат, VPS или общую облачную среду.
> Сам факт готовности кода не разрешает создание backup, DDL или активацию;
> дождаться отдельно согласованного окна. Перенос базы отложен на январь;
> в текущей работе никакие production backup/DDL/credentials не выполняются.
> Эта редакция относится к **фазе кампании №773**, а не отдельной фазе
> индивидуальных temporary credentials.

## 1. Точный охват и точки входа

- `ops/employee_password_campaign/start.sql` фиксирует одну когорту
  `NOT is_fired AND NOT is_super_admin` на момент запуска. Нет фильтра по
  ресторану, должности, территории или офису. Тайный гость включён, но после
  смены сохраняет только разрешённый Control. Суперадминистраторы и уволенные
  исключены. NULL-флаги, недопустимые логины (латинский шаблон abc12) и
  коллизии lower(login) являются стоп-факторами.
- Включение кампании само по себе не сбрасывает пароли и не отзывает сеансы.
  На следующем входе правильный старый пароль даёт 409, а не рабочую сессию.
  После смены атомарно изменяется пароль, отмечается членство и отзываются
  прежние web/Sales/Control/Табель-сеансы. Новый desktop flow выдаёт новую
  рабочую сессию только после смены; legacy-клиенты входят повторно.
- Проверены точки входа по коду: обычный портал, мобильный портал/iPhone,
  native Android, отдельные Staff/Admin, Sales, Control и Табель. Новая форма
  desktop — /first-login/change; iPhone — /first-login?mobile=1; старые
  Android могут вручную открыть /first-login на wokkeruser.ru. Отдельные
  веб-входы также направляют туда. Тайный гость не получает staff-сессию.
- Повтор start.sql не добавляет участников. Новые сотрудники используют
  индивидуальный first-login только после отдельного выпуска и проверки
  фазы 2; в фазе кампании FIRST_LOGIN и DELEGATED_RESETS остаются OFF.
  Повторно принятые или появившиеся после снимка не добавляются автоматически;
  их учитывать отдельным процессом.

## 2. Защищённая резервная копия и проверка восстановления

- Supabase Free не требует платного тарифа для ручного экспорта через
  PostgreSQL/CLI. Официально: https://supabase.com/docs/guides/platform/backups
  и https://supabase.com/docs/guides/database/connecting-to-postgres.
- Предлагаемое место после отдельного согласования владельцем: только его защищённый Windows ПК, локальный
  зашифрованный том (EFS/BitLocker либо другой уже доступный ему защищённый
  способ), приватный ACL, без синхронизации, без передачи файла в чат/CI/Library.
  Сначала проверить фактическое шифрование, свободное место и доступ владельца.
- PostgreSQL 17 совместимый pg_dump/pg_restore; прямое подключение, либо
  Session pooler :5432 при недоступном IPv6. TLS с проверкой сертификата.
  Действующие закрытые credentials вводит владелец напрямую в локальном
  защищённом prompt, не отображать URL/пароль в чатах/командной истории;
  не сбрасывать пароль рабочей базы ради этой операции.
- Существующие репозиторные скрипты:
  `scripts/backup_postgres.sh` (custom format, private mode, atomic write,
  pg_restore --list) и `scripts/verify_restore_postgres.sh` (только заранее
  подтверждённая пустая disposable база, --single-transaction). Windows
  эквивалент: pg_dump.exe с --format=custom --no-owner --no-acl --file,
  затем pg_restore.exe --list; для подключения использовать --password
  (hidden prompt) и параметры host/port/user/database без пароля.
- --no-owner/--no-acl намеренно исключают ownership и ACL: отдельно
  защищённо сохранить метаданные владельцев объектов, grants/default ACL,
  применимые role attributes/memberships, extensions и RLS/policies, без
  pg_authid, паролей ролей или сырых токенов. На восстановленной копии
  воспроизвести необходимые права, проверить фактическую non-super runtime
  роль. Не считать оглавление архива или synthetic fixture проверкой backup.
- Восстановление только в отдельную пустую локальную PG17, distinct от
  production, сеть/бот/уведомления выключены, никаких реальных отправок.
  Сравнить агрегатные количества таблиц/строк, ограничения и валидность
  восстановленных данных, проверить запуск приложения с синтетическим
  аккаунтом и реальной эквивалентной ролью. Зафиксировать время, объём,
  SHA256 файла в локальном журнале владельца и successful restore.
- Если экспорт/восстановление/ACL не подтверждены — STOP. Не заменять полную
  копию выгрузкой usernames/password_hash или SELECT * с персональными данными.

## 3. Миграции и фактический runtime preflight — фаза №773

Последняя подтверждённая production диагностика №762: **0 из 4** целевых
таблиц, actual sync/async identity совпала, но legacy роль обладает
BYPASSRLS, CREATEROLE, CREATEDB и REPLICATION. Это исторический read-only
снимок, не подтверждение текущего каталога или разрешение на операцию.
Перенос БД на январь; повторить metadata-only inventory целевой БД непосредственно
перед будущим согласованным окном.

1. **Перед DDL:** все feature flags OFF; backup/restore проверен в отдельном
   согласованном окне. Подтвердить точные target DB/схему, 0/4 (любая
   частичная установка — STOP), ordinary users + four session stores,
   required columns, exact password trigger 022, RLS visibility, current
   owner/ACL/default ACL. Проверить, что доступны независимые provisioning
   permissions, позволяющие установить роль и переключить owner внутри
   операционной транзакции. Не расширять existing app role.
2. **Provisioning only:** независимая LOGIN NOINHERIT, non-super,
   non-BYPASSRLS, NOCREATEROLE, NOCREATEDB, NOREPLICATION feature role,
   отдельное TLS verify-full подключение к той же database. Не менять
   общий DATABASE_URL, legacy ownership, global default ACL, Data API
   roles, push flags. Модель минимальных прав — точная матрица
   [dedicated role design](employee-password-dedicated-role-design.md).
   PostgreSQL 16/17 несуперпользовательский CREATEROLE может автоматически
   получить admin membership новой роли; снять временные memberships
   после provisioning. Runtime audit требует **0 memberships в обе стороны**.
   Если это невозможно средствами подтверждённого оператора — STOP.
3. **Установка:** только после отдельного согласия временно разрешить
   узкие schema USAGE/CREATE и REFERENCES(users.user_id), выполнить ровно
   один защищённый атомарный файл `ops/employee_password_campaign/install_four_tables.sql`
   с feature owner в подтверждённой схеме (обычно public). Не исторические
   065/067/068 отдельно. Никаких данных когорты/паролей. После
   установки отозвать CREATE, REFERENCES, временные memberships; schema
   USAGE сохраняется. Проверить absence of PUBLIC/Data API/extra column ACL,
   policies, linked sequences, force RLS; 4/4 owner-only, RLS on.
4. **Read-only audit:** только после OFF релиза №773, согласованного
   отдельного DSN и подтверждения credentials у владельца, включить
   `WOKKER_EMPLOYEE_AUTH_POOL_ENABLED=1` при
   `WOKKER_EMPLOYEE_PASSWORD_CAMPAIGN=0`,
   `WOKKER_EMPLOYEE_FIRST_LOGIN=0`,
   `WOKKER_EMPLOYEE_DELEGATED_RESETS=0`,
   `WOKKER_EMPLOYEE_BROWSER_CHALLENGE=0`.
   Dedicated sync/async audit uses actual separate direct identities,
   verifies `ops/employee_password_campaign/dedicated_pool_audit.sql`;
   при readiness blocked — STOP, без fallback и без увеличения grants.
   Первый этап OFF не переключает legacy issuers. Credentials только
   private deployment configuration, не выводить DSN/role names в логах.
   Старый `preflight_four_tables.sql` и №762 one-shot проверяют legacy
   профиль с broad table SELECT users/admin_audit INSERT; для новой role
   они **не являются разрешением**. Не выдавать лишние права ради их green.
5. **Агрегатно:** сверить eligibility, excluded superadmins, invalid
   login/unknown flags/case collisions = 0, already_started=false,
   enrolled=pending=completed=0, invitation/challenge rows=0. Не выводить
   идентификаторы, хэши, логины, пароли или токены.

## 4. Smoke, физические устройства и включение

1. Disposable PG17/16: exact 065/067/068 combined install, operator lock,
   actual direct LOGIN role и all seven issuer transactions, guest/super/fired,
   RLS/ACL drift, replay/expiry, atomic challenge, partial rollback.
   CI `tests/test_portal_employee_auth_pool.py` и exact portal workflow.
   Это не замена backup/restore, реального TLS или physical clients.
2. До массовой кампании — синтетические исключительные аккаунты в
   отдельном staging, реальный desktop/iPhone/current signed Android/legacy
   Android и отдельные веб-входы. Одно обычное подтверждённое login; approved
   desktop `/first-login/change` показывает заголовок «Обновите пароль»,
   только новое значение и подтверждение, не логин/старый пароль.
   HTML/JS сохранены побайтно от approved №693. Legacy fallback
   `/first-login` остаётся отдельным способом совместимости, его фактическая
   способность на старых физических устройствах не подтверждена.
   Проверить успешное завершение, отсутствие старых revoked sessions, права
   guest, superadmin exemption и отказ при ошибке выдачи. Не проводить
   массовый production start ради smoke.
3. Фаза 1 не смешивается с индивидуальным FIRST_LOGIN/DELEGATED_RESETS;
   не включать их ради production pilot. Если физический пилот требует
   temporary credentials, это отдельная фаза 2 с отдельным ACL и approval.
   Не начинать массовый запуск до выполнения физического сценария в
   изолированной среде и согласования окна.
4. **Однократный cohort start**, только после всех gates и отдельного
   согласования: остановить конкурирующие user creation/role/firing
   operations. Feature runtime не имеет сильного table LOCK и не получает
   broad UPDATE. Подтверждённый оператор в **одном соединении/транзакции**
   получает SHARE ROW EXCLUSIVE users lock под законным legacy owner,
   переключается локально на feature owner, исполняет остальную часть exact
   `start.sql` и делает COMMIT в той же transaction. No separated sessions.
   Если требуется временная operator membership, применить и снять только
   в согласованном закрытом окне до повторного direct-role audit и до
   включения campaign; не оставлять permanent membership. Нет проверенного
   оператора/возможности однотранзакционного перехода — STOP.
   Сверить exact eligible / excluded, enrolled=pending=eligible_before,
   completed=0, marker singleton, no super/fired/unknown. Не менять пароли
   или существующие сессии. При неожиданном результате не повторять
   start, сохранять историю и сверить причины.
5. **Активация:** после нового direct sync/async audit ready без drift,
   exact deployed commit + security audit resolution, подтверждённого
   physical smoke и отдельной авторизации согласовать campaign=ON и
   browser challenge=ON; dedicated pool ON, FIRST_LOGIN/DELEGATED_RESETS
   остаются OFF. Не переключать global DB_URL. После перезапуска проверить
   health/контрольный вход и агрегаты. Если любая реплика не совпала или
   роль blocked — остановить, не fallback.

## 5. Откат и доказательство

- До первого запуска: feature flags OFF, не стартовать. Не DROP пустые
  таблицы без отдельного DDL согласования.
- При сбое кампании остановка = все обслуживающие экземпляры
  campaign OFF, browser challenge OFF и dedicated pool OFF, подтверждённо,
  без старой ON реплики. Не удалять marker/members; completed новые
  пароли и история остаются, pending используют прежние пароли. Не
  восстанавливать revoked sessions/hashes. Живой challenge OFF не
  завершится, но запись может остаться; перед повторным согласованным
  включением выдержать полный TTL 300с после последней ON реплики и
  агрегатно подтвердить отсутствие живых challenge. Запись новой когорты
  не повторять. См. отдельную репетицию partial rollback №784.
- Не включать индивидуальные temporary credentials для аварийного
  восстановления без отдельной проверенной фазы 2/ACL. Full production
  restore — отдельный disaster recovery с согласованием возможной потери
  изменений; не обычный откат flags.
- Синтетическая репетиция доказала сохранение исходного pending и
  superadmin access, новых completed hashes, отсутствие resurrected tokens,
  membership history при OFF и повторный pending guard после TTL.
  Она не доказывает physical devices, все реальные реплики, TLS/role
  provisioning, backup/restore. Ни одной production операции здесь нет.

## Минимальные согласования, которые фиксирует оператор

A. Защищённая полная backup + отдельный verified restore на ПК владельца.
B. Защищённый атомарный DDL четырёх таблиц и узкая роль/ACL коррекция при необходимости.
C. Диагностический запуск фактического runtime (если нужен) и отдельный
   маленький физический smoke на синтетическом аккаунте.
D. Точное число eligible/excluded, окно и однократный массовый start.
E. При необходимости остановка/откат flags и отдельный disaster recovery.
