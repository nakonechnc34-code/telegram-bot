# Runtime pool evidence: startup-only, no rollout

This is a fixed catalogue report. OFF unless both `WOKKER_PUSH_POOL_AUDIT_ENABLED=1` and a canonical, fresh UUID `WOKKER_PUSH_POOL_AUDIT_RUN_ID` are set in an explicitly authorized release. A single persistent marker suppresses repeats. Do not set sender, audience, binding, rollout, V7 or enrollment flags. The existing legacy sender remains unchanged.

Use one controlled deployment/restart **combined with the separate authorized password preflight** if both changes and the exact single deployment are approved; do not make a second restart just for this report. Release approval, Amvera scheduling and the new UUID are external operator decisions. Do not reuse a run UUID. Check health and the specific expected revision before and after deployment; remove the diagnostic flags at the next authorized deployment (do not create a standalone restart merely to clear the one-shot marker).

The HTTP work-notification handlers use `db.get_conn()`; async code uses `db.get_pool(app)`. Both use the same configured DB_URL, but the live role and session identity can differ from configuration and from one connection to another. The report queries both **actual pools** using repeatable-read read-only transactions; limits: statement 2s, lock 1s, total report 12s. The sync transaction is explicitly rolled back. It compares current/session/database identity internally and emits only equality plus fixed booleans/counts. It does not print roles/databases, DSNs, employee or device rows, tokens, login, credentials, exception details, pilot IDs or arbitrary flag values. A timeout is unavailable, not readiness. The public log entry is named `WOKKER push pool audit` and contains the opaque authorized run UUID.

Interpretation:
- `blocked_pool_identity`: unequal current/session/database identity OR differing catalogue evidence. Never infer the actual pool from pg_stat_activity alone.
- `blocked_pool_role`: either pool has unexpected SET role, superuser, BYPASSRLS, CREATEROLE/CREATEDB/REPLICATION. Do not fix by granting broader access.
- `missing_catalogue`: exact readiness inventory is incomplete (19 relations, 6 roles, 8 columns required in this inventory). Check the isolated migration/recovery plan in #691 and the narrower ACL review #744 before considering any production DDL.
- `blocked_portal_rights`: catalogues present but expected portal inheritance or executable public entry points are missing.
- `catalogue_present_review_required`: still **not** release readiness; relation ownership/ACL/RLS semantics, restore, provider and physical device checks remain.

The dedicated sender audit `utils/wokker_notification_db_preflight.py::news_db_preflight_context` already exists, using explicit dedicated News DSN and verified TLS. Its guard intentionally disallows active sender/staff gates. It cannot safely be invoked while the existing legacy sender is active and does not authenticate the app pool. Separate Schedule/iOS admit checks also exist but must not be activated solely to diagnose. The new report proves neither dedicated sender credentials nor physical delivery; it does not open a sender connection, call provider, take/claim, enqueue, send, or change database objects. It never outputs a "ready" status.

Do not change existing legacy sender settings to satisfy this diagnostic. The pre-existing admin read-only inventory remains a useful comparison baseline, but does not prove which role the app is using.
