# OFF candidate: existing employee central login, not a rollout

User direction: current employee login and Sales priority, no password reset,
new role grants or permission broadening. This candidate reuses actual
portal_session HTTP native handler (existing validation, PBKDF2 verifier,
Host/Origin/rate-limit/HMAC cookie, desktop/mobile); owner-only implementation
unchanged and mutually exclusive. Employee backend explicitly requires old
employee flags 0, separate login and session functions, no legacy DB fallback.

Function-only actual PG17.12 fixture, not real target DDL: two NOLOGIN
function owners with only necessary column grants and separate runtime
LOGIN/session roles EXECUTE only (no direct users/verifier/session/business
SELECT/UPDATE or schema/TEMP). One canonical lookup with duplicate deny,
existing verifier returned only to isolated auth service for unchanged
PBKDF2 verification; rotate rechecks row lock and live verifier; session
reader sees live identity/role/permission/restaurant projection without
verifier, exact new HMAC session store, TTL matching old 30 days. No verifier
or password copied, no old session reused, no credential reset. Inactive,
blocked, fired, mystery guest, null account flags, duplicate and pending
password denied. Scoped trigger revokes new sessions on credential/role/
permission/restaurant/assignment changes and duplicate collisions only;
old public web_sessions unchanged.

Actual target requires separate approved exact owner smoke, protected catalog/
ACL review, aggregate checks for account flags/logins and unchanged existing
roles, new employee role/function/trigger deployment plan and peer HBA
review (fixture roles/trust never copied live), independent application
rate-limit/transport and employee approval. Any unknown flags or duplicate
hold rather than infer permissive default. Mystery guest Control path remains
held in Sales-only pilot. Future employee gateway workspace only advertises
Sales if existing effective sales_access and role/scope permits; existing
Sales peer source and rechecked scope independently verified by Sales task.
This PR does not mount public employee workspace, real Sales route, or
change production source, DNS, roles or database. No broad employee launch.
