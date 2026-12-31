# OFF: общий фактический read-only synthetic комплект CONTROL/Табель/Заказы

Переиспользует pinned local source-only #963 receipt, #967 b64192000dd50ecd00f7d9940e07c7227afda338, #968 ce0531f5cd869b7e9f000ac5beb825447b5818cf, #970 b5e8534724dec1eb6934647af9eb9c43733fb183 и #944 cd2552b0eba2d96b2e7c7552f6e9623ed0cabe8f. Один настоящий (синтетический) центральный HTTPS login, теперь **все три peers возвращают actual read data**, data-free entry probes не монтируются. Комплект не включает Sales, iiko, Telegram и не повторяет их performance/physical tests. Накладные полностью HOLD, не включается существующий invoice Lab.

- CONTROL — только actual registry/report ordinary; Табель — только actual portal restaurants + GET workspace с серверным marker после auth; Заказы — только actual POST /api/portal/orders/{setup,history,form,territory_queue,summary}. Старые login, любые write/payroll/matrix/import/PDF/photo/supplier/approval/send, invoice и страницы не смонтированы или отвергаются до handler. Никаких UI production claims.
- Новая synthetic PG17 на tmpfs с четырьмя DB, отдельный auth login и три isolated read-only DB login. Три UID, 3 private socket volumes, separate HMAC one-shot peer proof, no cookies/session DB/admin password в модулях; mutual DB CONNECT deny auth и всех трёх readers. Exact #944 10 security-barrier projections and negative ACL tests even read-only GUC off; actual procurement.operation() with from_portal=True in explicit read-only transaction. Existing portal/method/role/body checks unchanged, last DB call only through private reader, re-auth after IPC.
- #944 fixture identities and order data (not real), same expected role/scopes and exact eleven read cases, corrections/totals, missing/closed/foreign point denial, HR/RP/guest deny Orders, moving fixture point and revoked session. DTO parity after restart, original order/batch/adjustment rows unchanged. Real Control and Tabell through the same owner cookie while Orders is stopped; their container IDs/start time unchanged. Existing #968/#970 dedicated role suites are not redundantly rerun here. No claim of per-actor DB-level RLS or actual office/payroll/invoice scope.

## Один закрытый source-only operator

Только на отдельном чистом synthetic Engine с Debian Docker26.1.5+dfsg1 / Compose2.26.1-4 и previously verified root-private #963 SOURCE_BUILD_ONLY receipt. Exact public git fetch pins in CI; no token, no new registry/PyPI transfers during this offline step:

```bash
sudo unshare --net -- python3 -I tests/module_orders_read_off/run.py --synthetic <private-963-state> <exact-commit>
```

Overlay image IDs локальные (не hash старого OCI архива). Новое случайное Compose project; только его ресурсы удаляются в cleanup. CI privileged empty-engine harness never runs on VPS. No real data/credentials/restore paths or production config accepted. Отдельно требуется real central/auth compartment, safe production-equivalent read projections and ACL, one narrow owner pilot and approved parity before actual launch; existing historical Sales proof does not authorize other modules. Никакой main/Amvera.
