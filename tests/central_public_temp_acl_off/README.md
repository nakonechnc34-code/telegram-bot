# OFF · candidate central PUBLIC/TEMP ACL

Only synthetic PG17.12 fixture. No operator apply command, real cluster connection,
data, credentials, Amvera, deployment or release. The exact existing target
catalog #991 is an input to a later independent review, not authority to change
its ACL. Do not copy this fixture to the restored database.

## Exact source classification

Old deployed source SHA `65f2deff806eac5ce31913ce66597437baf08af8` definitions:

- 023_control_private_drafts: control_clear_completed_private_drafts.
- 030_control_email: control_email_recipients, control_enqueue_email_on_completion.
- 024_control_guest_report_review: control_guest_evidence_public, the three
  control_guest_evidence_{check,history,photo}_revision triggers.
- 018_control_guest_identity_history: control_remember_guest_identity.
- 022_control_session_revocation: control_revoke_sessions_on_user_change.
- 009_timesheet_approval_locks: guard_timesheet_approval_edit.
- 021_timesheet_cell_edits: log_timesheet_cell_edit.
- 064_mobile_medbook_grants: wokker_specialist_position,
  wokker_medbook_grant_position_lock; 066_mobile_medbook_flagged_specialist
  replaces employee_change and position_change and adds flagged_policy_v1.

All 16 exact source definitions are materialized only in a new disposable
fixture. The targeted job emits source catalog definition hashes (with
search_path=pg_catalog). Compare to the independently captured #991 actual
catalog per routine, exact signature/return type/invoker/language/volatility
and definition digest. A name match alone or an unequal digest is not
acceptance. No function code text is emitted.

Twelve routines return trigger and are not directly callable as a normal
function. Runtime must lack TRIGGER privilege, relation CREATE and TEMP;
position_lock contains an advisory-lock operation, so invented trigger
contexts must not be possible. Two ordinary source invoker routines
control_email_recipients and control_guest_evidence_public read protected
control settings/directory/template relations; do not grant any of those
underlying tables/columns to auth roles. Fixture exercises actual calls
and confirms denial, not merely a catalog count. Two ordinary source
helpers specialist_position (string normalization) and flagged_policy_v1
(constant true) have no data/provider action. Retain existing PUBLIC
EXECUTE for reviewed unchanged routines; no blanket/schema revoke.
Changing any function grants requires an exact separate preservation plan
for its legitimate existing callers. Built-in pg_catalog capabilities are
not comprehensively sandboxed by this fixture.

## Scoped proposal (OFF, review only)

Observed physical candidate has PUBLIC TEMP and CONNECT, one PUBLIC schema
USAGE, no PUBLIC app relation/column grants. A role inherits PUBLIC even
NOINHERIT; qualified SQL alone does not remove TEMP or CONNECT.

1. Independently identify actual legitimate TEMP consumers. Review exact
   current DB ACL/role memberships, collect a private approved role list,
   prove no unknown required consumers. Proposed single-database change:
   explicit replacement TEMP grants only to reviewed existing legitimate
   roles, then remove PUBLIC TEMP on **only the target postgres database**.
   No blanket role/schema/function revokes. This can affect existing roles;
   require explicit separate owner approval, rollback plan and fresh catalog
   attestation immediately before any DDL. Keep runtime roles NOLOGIN until
   ACL and closed health approval. If preservation cannot be proved, HOLD.
   Do not automatically grant TEMP to every role, or remove TEMP from
   unrelated databases.
2. Actual runtime connection only through protected local socket, exact
   database and role-specific reviewed pg_hba rule (reject other DBs for
   this role), preserve existing root peer and unrelated access. Runtime
   NOINHERIT, NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOBYPASSRLS, no role
   memberships/SET ROLE, CREATE, TEMP, TRIGGER, app base access.
3. Exactly approved stable owner principal and independently verified
   current authority + canonical login. Row predicate requires non-null,
   nonempty login, exact casefold binding, active superadmin=true,
   fired/blocked=false (NULL is deny), non-guest. Independently prove
   matching login count=1 later under authority; a fixed-PK view alone
   is not global login uniqueness. Do not add a global NOT NULL or new
   index based on this fixture. Base users/owner/RLS/three existing triggers
   unchanged, no verifier copies.
4. Qualified SQL only: central_pilot.auth_owner for fixed verifier read +
   computed lock-sentinel update privilege, dedicated NOLOGIN view owner
   exact base SELECT columns + UPDATE(user_id) solely for locking;
   central_pilot.session_owner excludes verifier and belongs to separate
   read/session role. Never hand a verifier to module readers or output it.
   New empty constrained central_pilot.web_sessions token HMAC store with
   one owner, separate required INSERT/TTL/DELETE grants. Existing old
   sessions untouched. This fixture proofs ACL and SQL only, no native login
   adapter or real authorization.
5. Authoritative campaign/first-login flags, current owner authority, actual
   exact function/trigger fingerprints, existing role preservation and
   durable new-store revocation must all be established. Do not turn campaign
   off to bypass dedicated-pool gate. A short owner-only frozen pilot still
   needs owner-entered login, explicit logout/expiry/revoke/cleanup.
   Permanent access for all employees is a separate task.

Actual operator DDL/credential generation/connection/opening ingress or DNS
is out of scope. The fixture proves a legacy synthetic TEMP consumer
retains access while both new roles cannot create temp/ordinary relations;
function PUBLIC EXECUTE unchanged; two data-reading invoker calls denied,
pure helpers callable, trigger function direct invocation/attachment denied;
qualified owner/session split and old sessions separation. No real data or
provider. The physical portal remains OFF.
