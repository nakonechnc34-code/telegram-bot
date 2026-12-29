# Стоп-листы: отдельный оператор установки без смены legacy DB_URL (OFF, review)

Не инструкция для самостоятельного выполнения в рабочей БД. Никаких действий
без отдельного решения пользователя, фактического подтверждения каждого
SQL-права и условий восстановления. Не переносить данные, не читать пароль
приложения, не выводить пароль оператора в GitHub, чат, логи или SQL history.
Все имена и пароли в тесте — синтетические.

## Почему не второй storage pool

Фактическая сверка приложения показала одинаковую SQL-роль в sync/async;
если оператор SQL работает под тем же session_user, существующий review-only
DDL правильно отказывает. Не отключать эту проверку и не менять legacy
DATABASE_URL/атрибуты роли. Два самостоятельных пула не дают атомарной
гарантии удержания авторизации: потеря legacy-соединения освобождает
users/restaurants locks, а отдельная storage transaction способна затем
успешно commit. Для черновика не плодить эту гонку.

Сохраняется доказанный путь одной transaction: актуальный действующий
superadmin, owner и restaurant scope проверяются и блокируются прежним
способом; затем SET LOCAL ROLE в NOLOGIN writer, forced RLS actor isolation,
commit/rollback одной connection. Для list/save введены локальные пределы
lock_timeout=1s, statement_timeout=4s, idle_in_transaction_session_timeout=8s.
Отказ — 503 без повтора/подстановки legacy-привилегий. Это ограничение
SQL-запросов и lock hold в отсутствии активного запроса, не жёсткий общий
deadline всей HTTP-операции. Здесь нет сети, внешнего provider или другого commit.

## Минимальный commissioning (сначала строгая сверка; пока OFF)

Если имеется уже подходящий отдельно авторизованный оператор, не создавать
лишнюю роль. Иначе допустимость следующей последовательности должна быть
доказана для текущего DB owner и отдельно одобрена. Создание operator/login,
доступ к нему и применение SQL — отдельные production действия.

1. Реальная owner-only preview диагностика фиксирует точный runtime
   session_user; отдельный оператор подтверждает свой current_user /
   session_user, право создавать роли, отсутствие конфликтующих feature
   namespaces/roles и отсутствие широких PUBLIC ACL/SECURITY DEFINER.
   Нужны PG16/17, проверенный канал TLS/direct или подходящий session pooler,
   не production runtime password. Legacy owner должен действительно иметь
   CREATEROLE и право выдавать CREATE на БД. Не повышать его права.

2. Если отдельного оператора нет, под текущим уполномоченным владельцем
   можно отдельно согласовать новую временную роль (например,
   wokker_stoplist_provisioner_v1), первоначально NOLOGIN, CREATEROLE,
   NOINHERIT, без SUPERUSER/BYPASSRLS/CREATEDB/REPLICATION. Нужен только
   отдельный защищённый login и временный CONNECT и CREATE **WITH GRANT OPTION**
   на текущую БД (CONNECT без grant option). Никаких legacy table/schema
   привилегий и членства в legacy роли. Пароль устанавливается через
   защищённое приглашение psql \password или эквивалентный штатный безопасный
   ввод, не SQL literal, не чат и не source. Реальный отдельный
   credential и TLS-проверку должен подтвердить оператор. Только после этого
   разрешить временный LOGIN.

3. Под собственной, независимо аутентифицированной временной ролью в
   одной явной transaction создать ровно wokker_stoplist_plan_owner и
   wokker_stoplist_plan_writer как NOLOGIN NOINHERIT, без повышенных
   атрибутов и без parent memberships. На PG16+ не-super CREATEROLE
   получает автоматический admin-only grant созданной роли (SET/INHERIT
   false). Оператор получает только временный SET owner (не INHERIT), с
   собственным grantor. Установить transaction-local reviewed_off_plan_v1
   и точный legacy app_role, выполнить существующий
   docs/sql/stoplists-plan-drafts-role-review.sql. При известном нарушении
   условия, несовпадении каталога или отказе — ROLLBACK, не расширять grants.
   Проверка целевого oid использует системный каталог, а не regclass под временным оператором без USAGE: отдельного доступа к приватной схеме не добавляется. По окончании отозвать свой временный self-grant на owner, сохранить лишь
   автоматический admin-only grant. Не использовать CASCADE, не отзывать
   bootstrap grant от имени суперпользователя. Сверить exact RLS/ACL,
   отсутствие PUBLIC/Data API privileged access и отсутствие новых данных.

4. После отдельно согласованного COMMIT закрыть все временные operator
   connections. Под legacy owner отозвать новый прямой CONNECT/CREATE
   (без CASCADE) и установить оператору NOLOGIN NOCREATEROLE PASSWORD NULL.
   Проверить отсутствие SET/INHERIT owner/writer membership; admin-only
   bootstrap grants могут остаться, но оператор закрыт, пароль удалён.
   Это не барьер от уже привилегированного legacy DB owner: он по-прежнему
   обладает прежними полномочиями, но новые операции storage изолированы,
   никакого глобального переключения role/credentials. Не оставлять
   действующий временный login или CREATE. Если cleanup не подтверждён,
   оставить feature OFF и решить его под контролем.

5. В фактическом runtime отдельно проверить owner/ACL/RLS, отсутствие
   наследования writer, точный SET-only membership, no-login и no-extra
   permissions, отсутствие existing feature data. ADMIN preview остаётся
   read-only, PERSISTENCE=0 до явного отдельного согласия. И после сохранения
   это только черновики: stop-list источник и отправка остаются OFF.

## Воспроизводимая проверка и восстановление

Новый tests/test_stoplists_provision_operator_pg.py исполняет полный путь
на disposable PG16/17: реальный отдельный non-super legacy owner (с
CREATEROLE/CREATEDB/BYPASSRLS) создаёт ещё один actual login, тот независимо
создаёт feature roles и выполняет точный DDL. Проверяются полный rollback
всех новых объектов/role memberships и повторный fixture install;
недоступность legacy identity/rows для оператора, исходные атрибуты
legacy role, hostile Data API default ACL, retire operator, отказ чужой
runtime role без записи, сохранение/повтор/revision и отсутствие доступа
другого owner, bounded lock timeout, конкурентное снятие роли и закрытие
ресторана при удерживаемой scope lock после SET ROLE, два update с одной
ревизией (один commit, один conflict). Никакого provider/Telegram.

Полный rollback в тесте — доказательство обратимости **пустой
additive feature migration**, не восстановления всей production БД.
Для реальной установки требуется отдельно подтверждённая recovery
политика/проверенное восстановление. Не копировать production данные
для теста и не заявлять full backup/restore по результату fixture.
При rollback после включения ADMIN/PERSISTENCE сначала выключить новые
флаги. При наличии сохранённых черновиков не удалять их автоматически:
оставить закрытые новые объекты/ACL до решения владельца. Подтверждённое
удаление только пустых feature objects/roles — отдельная операция, без
затрагивания старых таблиц, role attributes или других систем.
