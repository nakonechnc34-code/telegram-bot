# Native owner OFF stage and exact rollback

Synthetic only until separate explicit owner approval. Do not run even review on
a different DB. The two operator SQL files never create LOGIN roles, alter HBA,
send notifications or perform a native login. Existing users and sessions stay
unchanged. Four fixed new NOLOGIN, NOINHERIT, connection-limit-0 roles; scoped
column grants to two NOLOGIN view owners, private schema, split qualified
views, empty session store, one new scoped SECURITY DEFINER trigger. Existing
three user triggers and 16 public routines unchanged. No raw canonical login or
login fingerprint in view/function DDL; the private binding stores stable UID
and plan pin only. No password verifier copied. Existing verifier accessible
only through login view later if a separately authorized role activation and
private runtime assembly is performed.

Before any actual work complete #1005 on exact protected restored PG17.12
database with independently refreshed source owner UID/canonical login pin,
authority consent/receipt, documented verified policy flags (not merely absent
tables), post-TEMP ACL, role/membership/trigger/routine pins. The stage script
reuses the #1005 gate and in apply mode locks users/old sessions within the same
SERIALIZABLE transaction (external freeze of all writers, role and ACL editors
still mandatory). No broad revokes. New role UID, auth and session projections
use strictly active state, global casefold uniqueness and a singleton private
binding. Any owner row update/delete or another account matching its canonical
casefold login (including duplicate insertion) permanently closes binding and
deletes only the private owner sessions. Restoration of old flags/login/duplicate
does NOT restore access; restage requires fresh authority/approval. This is
conservative frozen owner pilot only, not an all-employee or live-write route.
Owner view's base UPDATE(user_id) privilege solely for FOR UPDATE row locking;
runtime has no base grant, only computed sentinel UPDATE, which cannot change
data. Session owner has no verifier grant.

## Operator commands (fill local variables privately only)
Download/check exact pinned stage and unstage SQL files; retain read-only #1005
independent authority/policy review. No raw login/UID/fingerprint in chat.
```sh
umask 077
stage() {
  runuser -u postgres -- psql -X -w -qAt -v ON_ERROR_STOP=1 \
    -h /mnt/wokker-db-secure/socket -p 55432 -U postgres -d postgres \
    -v target_data_dir=/mnt/wokker-db-secure/pgdata -v target_db_oid="$target_db_oid" \
    -v target_system_id="$target_system_id" -v post_acl="$post_acl" \
    -v role_pin="$role_pin" -v membership_pin="$membership_pin" \
    -v users_trigger_pin="$users_trigger_pin" -v public_routine_pin="$public_routine_pin" \
    -v owner_uid="$owner_uid" -v owner_login_pin="$owner_login_pin" \
    -v owner_receipt_pin="$owner_receipt_pin" -v policy_receipt_pin="$policy_receipt_pin" \
    -v campaign="$campaign" -v auth_pool="$auth_pool" -v auth_direct="$auth_direct" \
    -v first_login="$first_login" -v delegated_resets="$delegated_resets" \
    -v browser_challenge="$browser_challenge" "$@" -f - < /tmp/native-owner-stage.sql
}
stage -v mode=review
```
Review is read-only and yields fixed markers, PRE_BASE_METADATA_SHA256 and
PLAN_SHA256 only (plus HOLD). Preserve as external approved plan receipt; no
privilege changed yet. Only after separately explicit scope approval of this
exact plan and reviewed owner receipt + policy provenance + writer freeze:
```sh
stage -v mode=apply -v approved_plan_pin="$approved_plan_pin" \
    -v approval_receipt_pin="$approval_receipt_pin"
```
Approval receipt is SHA256 of independently captured exact owner approval, not
self-issued. SQL checks pin format and exact plan match, not its provenance.
Retain exact output after COMMIT: APPLIED_MANIFEST_SHA256, PLAN_SHA256,
PRE_BASE_METADATA_SHA256. Four roles remain NOLOGIN/limit0, no HBA and no login.
Absent/invalid inputs, changed pins, scope mismatch, SQL errors or runtime
activation => HOLD, not a second retry with loosened gates.

Rollback is separately reviewed and approved, ONLY before real LOGIN/HBA
activation. Refuses live sessions, non-NOLOGIN roles, changed manifest/objects,
role memberships and prior catalog drift. No CASCADE; unexpected dependencies
rollback transaction. It drops exact staged objects and only added grants/roles,
then verifies normalized old metadata ACL, role/membership, old trigger/routine
and DB ACL pins. It intentionally does not delete old sessions/users or restore
PUBLIC TEMP (that separately approved prior action remains).
```sh
unstage() {
  runuser -u postgres -- psql -X -w -qAt -v ON_ERROR_STOP=1 \
    -h /mnt/wokker-db-secure/socket -p 55432 -U postgres -d postgres \
    -v target_data_dir=/mnt/wokker-db-secure/pgdata -v target_db_oid="$target_db_oid" \
    -v target_system_id="$target_system_id" -v applied_plan_pin="$applied_plan_pin" \
    -v applied_manifest_pin="$applied_manifest_pin" -v pre_base_metadata_pin="$pre_base_metadata_pin" \
    -v post_acl="$post_acl" -v role_pin="$role_pin" -v membership_pin="$membership_pin" \
    -v users_trigger_pin="$users_trigger_pin" -v public_routine_pin="$public_routine_pin" \
    "$@" -f - < /tmp/native-owner-unstage.sql
}
unstage -v mode=review
# Only after fresh approval of exact ROLLBACK_PLAN_SHA256:
unstage -v mode=rollback -v approved_rollback_plan_pin="$approved_rollback_plan_pin" \
    -v rollback_receipt_pin="$rollback_receipt_pin"
```
No automatic restage/replay after rollback even if plan pin identical.
Actual operator role creation, native password entry, HBA/peer changes, app
mount, public ingress and execution on a real VPS have NOT been tested by CI.
This proof is synthetic PG17 only.
