# Обязательная смена паролей: контрольный лист запуска и отката

> План для оператора, не команда запуска. Все флаги остаются OFF. Не выполнять
> DDL, резервное копирование, изменение флагов, паролей, сессий или кампании
> без отдельно согласованного действия. Не переносить реальные данные в CI,
> исходники, Library, чат, VPS или общую облачную среду.
> Сам факт готовности кода не разрешает создание backup, DDL или активацию;
> дождаться отдельно согласованного окна.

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
  индивидуальный first-login; повторно принятые или появившиеся после
  снимка не добавляются автоматически, их учитывать отдельным процессом.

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

## 3. Миграции и фактический runtime preflight

- После подтверждённой копии и восстановления согласовать operator-only DDL
  отдельно. Только свежая установка одним атомарным файлом
  `ops/employee_password_campaign/install_four_tables.sql`
  ([защищённый порядок](wokker-employee-ddl-install.md)), а не исторические
  065/067/068 отдельно: default ACL Supabase может дать Data API доступ.
  Схема соответствует фактическому runtime search_path (production public
  нужно подтвердить). Любая частично установленная таблица — STOP.
- Создавать таблицы с согласованным владельцем runtime. Не использовать
  shared elevated SQL Editor как доказательство runtime доступа, не давать
  superuser/BYPASSRLS, не менять DATABASE_URL, не отключать RLS. Роли
  anon/authenticated/service_role не должны иметь привилегий на новые таблицы;
  явные default ACL Supabase надо проверить. При расхождении — stop, только
  отдельное узкое согласование исправлений новых таблиц, без blanket grants.
- `ops/employee_password_campaign/preflight_four_tables.sql` — дополнение
  к старому трёхтабличному отчёту. Выполнять фактической ролью приложения
  через psql с ON_ERROR_STOP=1, после четырёх таблиц. Read-only snapshot,
  statement_timeout 2s, lock_timeout 1s; row_security=off заставляет
  PostgreSQL отказаться при фильтрующем RLS, не даёт обхода.
- Строгие результаты: non-super/non-bypass, все 4 installed/owner,
  RLS enabled, not forced, runtime visible, no PUBLIC/other ACL/policies,
  0 Data API roles with access (including column and MAINTAIN), 0 owner-memberships, 0 non-owner column ACL, 0 linked sequences, ordinary tables only, CRUD true; users и четыре session stores
  имеют необходимые права и полную runtime видимость, admin_audit INSERT.
  Любое FALSE/NULL/error — STOP. Не выводить идентификаторы/хэши/токены.
- В отчёте cohort: unknown flags/invalid login/collisions=0, already_started
  false, enrolled=pending=completed=0, eligible_not_enrolled=eligible,
  open invitations/challenge_rows/live_challenges=0.
- Если прямой доступ runtime отсутствует, новый диагностический код может
  выполнить тот же фиксированный SQL через фактический app pool, но только
  после отдельного выпуска OFF и отдельного временного запуска с
  `WOKKER_EMPLOYEE_PREFLIGHT_ENABLED=1` и новым каноническим UUID
  `WOKKER_EMPLOYEE_PREFLIGHT_RUN_ID`. Логи содержат агрегаты/статус, не имена
  роли или schema, не DB URL. При status database_preflight_ready готова
  только БД, не backup/устройства/кампания. До установки таблиц тот же статус
  missing_schema с installed=0 возвращает только две дополнительные булевы
  величины: fresh_install_schema_ready (однозначная runtime schema, USAGE,
  CREATE, REFERENCES на users.user_id) и existing_dependencies_ready (6
  существующих хранилищ доступны по строгой metadata проверке и полной
  видимости RLS). Частичная установка не считается fresh. TRUE в обоих
  полях не разрешает DDL без backup/restore и отдельного согласования. После проверки снять флаг; не
  использовать старый трёхтабличный статус как доказательство 068.

## 4. Smoke, физические устройства и включение

1. На disposable PG17 с синтетическими сотрудниками: exact миграции,
   runtime non-super роли и preflight, контроль guest/super/fired, RLS/ACL,
   повтор start, reset→challenge→смена, concurrent/replay/expiry, отзыв
   сеансов и отказ при ошибке транзакции. Выполнять тесты в loopback
   portal_test: `python -m pytest -q tests/test_portal_employee_first_login.py tests/test_portal_employee_browser_challenge.py`.
2. В production не начинать массовый старт ради пилота: start.sql
   записывает ВСЮ когорту. После backup/DDL/preflight и отдельного согласия
   на flags выполнить маленький smoke только на заранее согласованном
   синтетическом активном аккаунте: включить индивидуальный first-login
   и browser challenge, campaign ещё OFF, delegated resets OFF.
   Проверить физический desktop/iPhone/current signed Android/старый Android
   (у старого вручную legacy URL), а также отдельные веб-входы. Никаких
   реальных работников, рассылок, тестовых паролей в чатах. Доступ к старому
   паролю не должен дать рабочую сессию на новом входе; после смены новая
   сессия и правильные роли; проверить отказ при отзыве/повторе и исчезновение
   индивидуальной записи/шлюза. Если tenant/пилот нельзя изолировать — stop.
3. Только после физического smoke согласовать флаг campaign и конкретное
   окно; включить campaign после согласованного перезапуска, пока таблицы
   пусты (без member ещё никого не блокирует). Сохранить `WOKKER_EMPLOYEE_DELEGATED_RESETS=0`. Убедиться, что
   секрет портала установлен и валиден, не выводить значение. Проверить
   рабочий health и свежий read-only preflight снова.
4. Исключить конкурирующие операции создания/увольнения/смены ролей на
   коротком окне. Запустить `ops/employee_password_campaign/start.sql`
   один раз согласованной не-elevated ролью. SQL берёт блокировку users, повторно проверяет NULL-флаги/логины/коллизии и отсутствие ранее записанных участников до первого старта,
   пишет только marker/members. До исполнения подтвердить exact число
   eligible, excluded super и пустой cohort. После: already_started
   до=false, enrolled=pending=eligible_before, completed=0, super/fired/unknown=0.
   При неожиданном результате не повторять и не удалять записи; остановить
   активацию и сверить причины. Проверить health и вход суперадмина.
5. Рабочие флаги campaign/first-login/browser challenge включать только
   явно. При обнаружении проблемы на одном клиенте остановить продвижение
   и зафиксировать агрегаты без персональных данных.

## 5. Откат и доказательство

- До первого запуска: выключить диагностический/новые flags, не выполнять
  start. Пустые таблицы не трогать без отдельно утверждённого DDL.
- Если сломался только desktop challenge: выключить лишь
  WOKKER_EMPLOYEE_BROWSER_CHALLENGE, legacy /first-login остаётся;
  незавершённые попытки повторяют обычный вход.
- Если campaign начата и incident требует приостановки: согласованно
  выключить campaign flag, оставить member историю, завершённые новые
  пароли и individual first-login/invitations. Не восстанавливать старые
  хэши/отозванные сессии, не удалять marker/members. Индивидуальный доступ
  восстанавливается узким authorised reset. Не выключать режим first-login
  пока существуют выданные временные приглашения.
- Полный restore production — отдельный disaster recovery план с проверкой
  потери изменений и подтверждением владельца, не обычный откат flags.
- Синтетическая проверка в test suite доказывает безопасный DROP четырёх
  новых таблиц только в disposable schema, сохранение синтетических users
  и sessions; это не является инструкцией для production и не доказывает
  наличие реальной резервной копии.

## Минимальные согласования, которые фиксирует оператор

A. Защищённая полная backup + отдельный verified restore на ПК владельца.
B. Защищённый атомарный DDL четырёх таблиц и узкая роль/ACL коррекция при необходимости.
C. Диагностический запуск фактического runtime (если нужен) и отдельный
   маленький физический smoke на синтетическом аккаунте.
D. Точное число eligible/excluded, окно и однократный массовый start.
E. При необходимости остановка/откат flags и отдельный disaster recovery.
