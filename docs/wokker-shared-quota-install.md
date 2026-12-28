# Общие login/POST-квоты: защищённая свежая установка, OFF

Фактические канонические определения из #701/#735 сохранены:
- `docs/sql/wokker-login-shared-limit.sql` (две таблицы + индекс);
- `docs/sql/wokker-post-shared-limit.sql` (две таблицы + индекс).

Они **не являются самостоятельным production-установщиком**. Login DDL
отзывает PUBLIC, но не включает RLS; POST FORCE-RLS отзывает PUBLIC, но
не исключает явные или default ACL Supabase. Раздельное применение также
не атомарно между двумя квотами. Read-only catalog на 28 декабря показал
0/4 целевых таблиц. Нельзя выполнять старые файлы по отдельности.

`ops/shared_quota/install.py` — невключённая операторская репетиция
(нет CLI, нет импорта приложением, не provisioning). Берёт точные pinned
SHA-256 тела двух существующих DDL, проверяет границы BEGIN/COMMIT и
выполняет в одной собственной транзакции только при fresh 0/4 и
отсутствии двух одноимённых индексов. Не меняет канонический SQL, старые
таблицы, конфигурацию, права schema, роли/default privileges либо runtime.
Схема public, имена таблиц и форма данных прежние. Lock/statement timeouts.

До каких-либо изменений:
1. Проверенные backup/restore и singleton, обе квоты OFF, никакой
   parallelling старой версии. Диагностика #762 (отдельно подтверждённая)
   или эквивалентное чтение обоих фактических пулов: login = sync
   `db.get_conn`, POST = async `db.get_pool`. Нужны exact effective
   role и session identity, owner role, role memberships, RLS/BYPASSRLS,
   schema permissions. Не предполагать, что SQL Editor role = runtime.
2. Если runtime superuser/BYPASSRLS/owner, API role, имеет schema CREATE,
   членство в owner/API или неутверждённый assumption/inheritance path,
   установка отклоняется. Не выдавать ad-hoc широких grants и не менять
   existing runtime роль; отдельно согласовать минимальный выделенный
   runtime доступ и повторить целевые проверки. Первый вариант доказан
   только для непосредственных изолированных ролей, PG17.
3. Подтвердить точное имя DB/admin operator + обе роли; отдельно вызвать
   read-only `preflight(conn, expected_database=..., operator_role=...,
   login_role=..., post_role=...)` на восстановленной копии, затем в
   согласованном безопасном окне. Результат — fixed status, без role
   names/DSN/ключей. Параметры не брать из непроверенного вывода.
4. Независимые случайные 32-byte HMAC keys создаются оператором в
   доверенной среде и никогда не выводятся в чат/PR/логи; в операторский
   helper только fingerprint и точный POST limit (домены
   `wokker-login-key-v1`, `wokker-post-key-v1`, см. existing runtime).
   Не подменять доказательство независимых ключей равенством fingerprints;
   одинаковые keys с разными доменами дают разные fingerprints.
5. Только отдельное согласование точного commit, role/config и операции
   установки: `install_four_tables(..., apply=True)` с idle explicit
   операторским соединением. В uncommitted fresh tables отзываются все
   прямые default ACL, seed по одной config row, FORCE-RLS 4/4,
   grants только verified sync/async roles (config SELECT; attempts
   SELECT/INSERT/UPDATE/DELETE, без ownership/CREATE/TRUNCATE/MAINTAIN).
   Отдельные роли не видят чужую квоту, одна проверенная роль может
   обслуживать обе. Политики RLS и effective права API/runtime, including
   PG17 MAINTAIN, проверяются до COMMIT; grant option отсутствует.
   Non-BYPASS operator seed POST config в новой uncommitted таблице до
   повторного FORCE-RLS; ни одна промежуточная ACL наружу не видна.
6. Любой blocker/exception откатывает *все четыре* в одном transaction.
   После успешного commit таблицы остаются инертными с OFF; не удалять
   автоматически. Lost commit acknowledgement: только read-only точная
   сверка 4/4 и security/config contract, не повторять DDL. Наличие даже
   одной таблицы останавливает fresh install. Отдельно согласовать
   восстановление/rollback при фактической активации, не обнулять counters.
7. Изолированно проверенный операторский SQL не равен рабочей установке.
   После согласованного install нужно доказать actual runtime-role
   read/check fingerprints и quota behavior через существующие маршруты.
   Временная verified traffic-free singleton пауза не менее 60s до любой
   cutover (локальные counters не переносимы), стабильный ключ/политика у
   всех процессов, доказать 429/503, valid login, old/new, actual ACL and
   no duplicate provider. Само переключение флагов/Amvera требует
   отдельного разрешения, не является результатом установки.

## Изолированная репетиция

`tests/test_wokker_shared_quota_install.py` только disposable PG17
`quota_install_test` на localhost, фиксированная synthetic DSN. Реальный
не-BYPASS owner, отдельные runtime roles, malicious default grants PUBLIC,
anon/authenticated/authenticator/service_role (BYPASS), другой grantee.
Проверить effective ACL/RLS, настоящий existing login.reserve/reset и
post.admit (раздельные реальные DB-пулы), 5/60s and mismatch, same role,
роль owner/BYPASS/API/membership denied, global inherited writer rejected,
атомарный rollback после full validation, частичная существующая схема
сохранена. Никаких real credentials, production data или provider вызовов.

Production identities, grants, actual backup/restore and route/traffic-free
cutover остаются не проверены. Этот код не разрешает включать zeroDowntime.


## Фактический результат диагностики #762 (28 декабря)

Оба действующих пула привилегированы (BYPASSRLS, CREATEROLE, CREATEDB,
REPLICATION, владение действующими таблицами). Они **не годятся** для
shared quota contract. Глобальный DB_URL не менять: иные модули
приложения используют этот же доступ. Следующий отдельный OFF этап —
выделенные минимальные sync login и async POST pool (или одна точно
проверенная роль для обоих), отдельные connection settings и прямые
session/effective identities; не SET ROLE из привилегированной сессии.
Каждый scoped runtime имеет CONNECT к целевой DB, USAGE public,
четыре права DML только для своей attempts и SELECT config; no ownership,
CREATE schema, elevated role attribute, role memberships in either
direction (except administrative superuser), grant option. Никаких
доступов к password/push таблицам не добавлять этим шагом.

До runtime wiring проверить actual default/PUBLIC/column/function
privileges по всему relevant scope и отсутствие обходных SET ROLE,
использовать минимальные production connection budgets. После
отдельного согласования проверить обе scoped pool identity/ACL через
реальные маршруты на восстановленной копии: ошибочные или missing
scoped settings при ON fail closed, прежний OFF путь неизменен;
отсутствие fallback к глобальному пулу; single-flight init/cleanup и
restart, connection loss fail closed, shared 429 limit and health.
Не менять login/iiko/notification runtime в этом PR и не активировать
квоты либо overlap до этой сквозной проверки.
