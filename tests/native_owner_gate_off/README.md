# Native owner preflight: OFF only, no login / DDL
Stacked on #1004. This operator script does not connect to a DB by itself. It is
a repeatable-read read-only SQL file with protected physical identity, DB owner,
exact **post** TEMP ACL and role/membership pins from #998, no existing reachable
non-super roles, schema/ACL/shape/trigger/routine guards, and aggregate owner
authority. #998 TEMP application is a separately approved prerequisite, not
performed here. Any mismatch fails closed before authority check.

Independently verify and privately supply stable owner UID; hash the exact
canonical login UTF-8 bytes locally, without newline, as `owner_login_pin`. This
is a login-name fingerprint, NOT a password hash; never post it, do not persist
it unnecessarily, keep inputs/outputs private. The SQL never selects password
verifier values, returns no login/UID or personal rows, and uses only counts
for exact active owner binding and global case-insensitive uniqueness (including
inactive duplicate login). Native password verification is not performed.
Keep all old user/role writers frozen; an aggregate point-in-time proof alone
does not ensure ongoing uniqueness when other writers resume.

Supply exact independent pins: `post_acl`, `role_pin`, `membership_pin` from
#998, `users_trigger_pin` from #991 detail, `public_routine_pin` from #991/#998
exact latest 16 invokers. Current role/ACL/routine state is freshly recomputed.
Do not infer campaign OFF from absent tables. Operator must independently
verify existing authoritative deployment policy and supply receipt SHA256 plus
all six normalized exact 0/1 flags, no secrets: `campaign`, `auth_pool`,
`auth_direct`, `first_login`, `delegated_resets`, `browser_challenge`.
First three must be explicitly 0; unknown or ON denies. The last three must
be known; pilot is existing active superadmin only, native first-login
challenge flow is not mounted/implemented for this pilot. A verified receipt
hash is an operator attestation, not a cryptographic proof of provenance
validated by SQL. Never change live flags to pass this gate.

Runtime command **review only** (run locally via already approved protected
peer operator; pass private inputs locally, never in chat/recording):
```sh
umask 077
runuser -u postgres -- psql -X -w -qAt -v ON_ERROR_STOP=1 \
 -h /mnt/wokker-db-secure/socket -p 55432 -U postgres -d postgres \
 -v target_data_dir=/mnt/wokker-db-secure/pgdata -v target_db_oid="$target_db_oid" \
 -v target_system_id="$target_system_id" -v post_acl="$post_acl" \
 -v role_pin="$role_pin" -v membership_pin="$membership_pin" \
 -v users_trigger_pin="$users_trigger_pin" -v public_routine_pin="$public_routine_pin" \
 -v owner_uid="$owner_uid" -v owner_login_pin="$owner_login_pin" \
 -v policy_receipt_pin="$policy_receipt_pin" -v campaign="$campaign" \
 -v auth_pool="$auth_pool" -v auth_direct="$auth_direct" \
 -v first_login="$first_login" -v delegated_resets="$delegated_resets" \
 -v browser_challenge="$browser_challenge" -f - < /tmp/native-owner-gate.sql
```
Only two fixed success lines mean the metadata and aggregate authority match.
Second line remains HOLD. No actual role/HBA/DDL/login approval, no
activation/public ingress/production. Independently review exact role-specific
native connection, pg_ident and pg_hba, session revoke trigger addition/rollback
without replacing three existing triggers, and private owner-entered login,
logout/expiry/revoke/cookie-module isolation before actual pilot. Never use
this review as authorization for permanent employee access.
