# OFF: actual Табель read-side behind common portal and Control neighbor

Только две read-точки: POST /api/portal/timesheet/restaurants и GET /api/timesheet/workspace. Существующий legacy POST /api/timesheet/restaurants, вся matrix/approval/payroll/export/edit/write, отдельный login, Накладные полностью закрыты. Для GET workspace сервер после реальной central cookie проверки сам создаёт внутренний X-Wokker-Portal: timesheet, входящий клиентский marker (даже правильный, повторный или чужой) запрещён на обеих точках. Исходные role/scope eligibility и действительные sync SQL functions сохранены, заменяется только финальный read call на private peer; после IPC cookie/actor повторно проверяется.

Переиспользует точные #963 SOURCE_BUILD_ONLY local receipt, #967 b64192000dd50ecd00f7d9940e07c7227afda338 и #968 ce0531f5cd869b7e9f000ac5beb825447b5818cf, плюс #941 71366717654cac9469c4da84893ee069ce2847e6 exact two projection ACL test/provision and workspace DDL. Control остаётся настоящим ordinary reader; Orders пока data-free entry. Временный source-only fixture overlay, no real data, DB sources, secret inputs, provider, Telegram or worker.

PG17 на отдельном tmpfs, Tabell DB/login, UID10006, separate socket/peer HMAC and password; read-only transactions; взаимные CONNECT deny auth/Control/Tabell, exact ACL tests with GUC off, matrix blocker. Проверки owner/HR/RP/TU desktop+mobile, ordinary/manager denied, guest after role change, active and office/closed exclusion, moved territory, workspace unchanged. Независимая остановка/перезапуск Tabell с фактическим Control read и Orders entry, central login сохраняется, logout in-flight denied. Не заявляется UI, реальная payroll/approval/office policy, production actor-level DB RLS или actual VPS execution.

```bash
sudo unshare --net -- python3 -I tests/module_tabell_read_off/run.py --synthetic <private-963-state> <exact-commit>
```

Только отдельный тестовый Docker26.1.5+dfsg1 / Compose2.26.1-4, свежий случайный project; точные fetch pins в CI. Проверяемый local source overlay, не прежний архив. Cleanup только своих контейнеров, томов и tags; CI privileged empty-engine harness не запускать на VPS. Дальше — отдельный actual Orders #944 read contract, Накладные требуют своего real read contract.
