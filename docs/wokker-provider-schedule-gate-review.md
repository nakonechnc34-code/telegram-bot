# Staff Schedule FCM distributed admission (OFF)

**Combined provider OFF candidate:** this file is the current scope summary. Prior stage documents record the evidence at their original commits; statements there about unwired lanes reflect that stage, not the combined tree. The stack installs no DB schema or roles, adds no default runtime action, and does not change Amvera singleton/zeroDowntime. No production benefit or performance change is claimed while all switches are OFF. #799 OPEN projection remains separate and its actual restored PG tests must be retained if later combined.

Stacked on #837, exact e2a8ddc6. Only the existing unified staff Schedule
FCM sender is newly wired; News remains as previously wired. No production
role, database, provider, configuration, migration, activation or release.

Absent/empty/0 `WOKKER_PROVIDER_SCHEDULE_GATE` preserves previous behavior.
ON requires the explicit **same** News FCM scope/generation and previous
staff News gate/local drain prerequisites. No additional Schedule scope
configuration; exact binding comes from the singleton operator-managed
News binding. Invalid config and unknown outcomes block local readiness.
Both actual sender roles reserve and claim in one committed transaction;
provider runs after commit. Delivery finish and permit finish share commit;
no-row closes as terminal without I/O, unknown/mismatch/cancel/commit loss
never retries or releases unresolved work. Existing schedule publication,
cancellation and V7 transaction settings unchanged.

Review SQL extends the uninstalled review primitive to distinct
`fcm_news` and `fcm_schedule` permit lanes. This is important: although the
two senders share the account gate, neither role can finish the other's
token even if given the entire synthetic fence tuple. Generic `fcm` lane
is retained only for earlier review fixture; real wrappers pin their own
lane. A separate restricted NOLOGIN Schedule definer has only reviewed
schema permissions; Schedule login has two exact EXECUTE wrappers,
no direct table or generic function access. Runtime checks role identity,
wrapper ownership/ACL, FORCE RLS and prohibited grants for every reserve.
Only reviewed operator can provision/change the common binding after
proven previous generation quiescence. Never infer quiescence from an empty
new schema while an earlier unguarded sender may exist.

Local offline 17/17 tests include actual News/Schedule transaction ordering.
Fresh isolated real PG16 direct News and Schedule logins passed both
catalog contracts, shared drain, cross-lane finish and generic/direct table
denial, unknown blocks whole scope (server stopped). Restored PG fixture
adds real claims with both restricted roles and actual atomic finish +
permit; wrong lane cannot finish other claim. New independent Schedule
process denied after old News process commits and shared drain begins.
No real provider, production source, actual app pair, platform grace or
live role verification. Fixture SET ROLE does not establish deployed
identity. Changes to base review DDL are for uninstalled draft only; any
previous real installation would require separately reviewed migration.

Remaining provider lanes: iOS and SMTP distributed wiring (local drain
only), legacy/nonstaff FCM, Sales/Telegram/Yandex/Vendor/CONTROL scheduled
workers, shared iiko pacing, login/POST real role and ingress, actual
old/new process grace and provider remote completion. Separate role/ACL,
backup/restore, source and rollout approval remain mandatory. No #774 ON.
