# Guarded private runtime candidate (no host activation)

Existing #1031 launcher remains HOLD. This separate entry is an actual
Unix-only smoke launcher after independent approved exact #1009 apply,
current owner authority, explicit activation approval and root-reviewed
runtime/peer mapping. All old employee auth features explicitly 0 by the
isolated launcher; no legacy DB, dotenv, provider, background or app.py.

Before running: reviewed owner-only #1009 stage applied with exact manifest,
four NOLOGIN/LIMIT0 roles and private session store. Independently review
and separately approve role/peer activation for only the two runtime roles
(`wokker_native_pilot_login`, `wokker_native_pilot_session`); the two view
owners remain NOLOGIN. No passwords. A dedicated nonprivileged local OS
runtime user and private socket directory; peer map must map exactly that
OS account to these two roles for this DB only, precedence before broad
local rules, reject other DBs/tcp. Root verify private PostgreSQL socket
system identity/device/inode, PG OID, actual role grants/HBA/pg_ident, no
other reachable private DB or business-data privileges. Review rollback
before LOGIN changes. Do not chmod PGDATA or expose a database TCP port.

Preferred private container with exact full source + reviewed overlay,
network none, read-only filesystem, no Docker socket, fixed numerical uid/
gid and verified actual host peer identity; bind only the protected Unix
PG socket directory read-only and the runtime-owned listener directory
0700. No TCP ports or public ingress. No separate browser credentials
or password reset. Owner puts existing WOKKER password only into the
previously approved trusted private login (not in command/receipt/chat).
Smoke actual login, workspace with held modules, logout and deny old
session; empty isolated sessions required before first smoke.

Root-owned receipt directory mode0750, group=dedicated runtime GID only;
file root:runtime-group mode0440, created separately after scoped runtime
approval, no symlinks. Session secret fresh private random 32 bytes hex,
not old key. Exact fields:
format=WOKKER_OWNER_PRIVATE_RUNTIME_V1, mode=PRIVATE_OWNER_SMOKE_ONLY,
runtime_uid/runtime_gid/owner_uid integers, session_secret (new lowercase
64hex), stage_plan_pin, stage_applied_manifest_pin, runtime_approval_pin
(separate authorization), hba_peer_review_pin, source_receipt_pin (64hex
independent operator receipts), target_system_id (exact protected PG),
target_db_oid integer, pg_socket_device/pg_socket_inode integers, created_at
and expires_at timezone ISO (max 30 min window), public_ingress=false,
module_writes=false. No raw owner login or password in this file. Root
operator is responsible for exact independent verified receipt provenance.

Create only dedicated listener directory /run/wokker-portal-owner-pilot
owned by runtime UID mode0700. After actual authorized role activation,
execute exact verified Python/dependencies/source as that nonroot runtime
account: `python3 -I -B deploy/closed_portal_owner_off/private_owner_runtime.py --receipt PRIVATE_ROOT_GROUP_RECEIPT`.
Startup checks exact root file ownership/group, receipt deadline/flags,
local protected PG socket identity, actual role effective privileges,
no base app/schema/sequence/SECURITY DEFINER access, split private owner
view and session ACL, live owner projection/zero private sessions. It creates
only the local Unix socket mode0600, max 30 minutes. No automatic apply or
public transport. This does not independently verify root policy receipts,
HBA rules or protected PG system ID; those are prior separate root gates.

Existing domain: independently authorized temporary static branded status
page can return 503 (Retry-After, no login fields or credential collection).
When private owner login/logout works and authorization scope is approved,
separately review TLS certificate/hostname/DNS and public reverse proxy with
strict canonical Host/Origin, owner-only native login and explicit path
allowlist, upstream throttling and no insecure credentials. Never expose
Unix runtime by weakening directory ACL or public TCP bind. No employee
rollout/module access until separate verified rights and peer routes.
