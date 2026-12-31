# OFF: actual ordinary CONTROL reader behind shared central entry

Новый step после #967. Не повторяет benchmark, браузерный тест #955 или Sales. Из предыдущего source-only слоя #963 берётся проверенная локальная private receipt и образы. Из #955 470d78fcda2a94066405937d7e819b0e598106b2 точные fixture seed, IPC peer и шесть профильных SQL; из #939 b0d2d29fa7890c777cac193dfc4dcb5fefc7844b — ACL и four projections, из #936 825fbef6f8a6336895d89b00382fa07f40c13e27 — одноразовый proof. Всё закреплено по git objects, без передачи архива или токена. Не меняет рабочие маршруты/миграции: overlay в закрытой сборке.

- Новый синтетический PG17 на tmpfs с двумя базами, distinct auth/Control reader credentials, взаимный CONNECT deny. Reader — отдельный UID, no TCP, no ports, no external traffic, read-only root, только свой socket/keys, не получает cookie, identity DB, admin key или ключ сессий. Portal не получает Control DB password. На IPC передаются минимальные actor/scope/validated request и one-shot HMAC по существующему test protocol.
- Реальные `/api/portal/control/registry` и `/api/portal/control/report`: исходная auth/method/role/scope/body decision и SQL functions, заменена только финальная DB connection на private reader. Перед ответом повторная central cookie/actor проверка. Владелец и HR, ТУ desktop (1) / mobile (2) по существующей политике, standards completed-only, deny US/guest, scope moves, hidden/closed/office/malformed, отсутствие raw photo/actor bytes. Это синтетические данные с заранее созданными ролями, не изменение рабочих прав.
- Exact #939 ACL tests with default read-only GUC off, check row digest unchanged, down→up с проверкой соседних контейнеров, отзыв состояния и logout in-flight. В этом профиле Tabell и Orders только ранее проверенные entry probes. Накладные полностью HOLD. Никаких фото/PDF, выполнения/редактирования/отправки, iiko/Telegram. Не заявляется DB row-level-per-actor, UI/browser/full production parity.

Команда только для отдельного чистого тестового Engine, не для production:

```bash
sudo unshare --net -- python3 -I tests/module_control_read_off/run.py --synthetic <private-963-state> <exact-commit>
```

Требуется exact Debian Docker 26.1.5+dfsg1 / Compose 2.26.1-4 и указанные git objects. Отдельный случайный проект, не использует восстановленную БД. Cleanup удаляет только его контейнеры, тома и новые overlay tags. CI harness запускается только в своём offline Engine, не на VPS. Дальше — только отдельные reader адаптеры #941 и #944; расширение ACL, действующие учётные записи и любой реальный запуск остаются HOLD.
