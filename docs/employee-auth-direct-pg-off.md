# Dedicated employee auth: local direct PostgreSQL (OFF)

The employee-password campaign remains separately gated. No role, schema, credentials,
campaign state, migration, or deployment is changed by this PR. Existing provider CA
and existing non-campaign routing remain unchanged.

For the approved co-located application and PostgreSQL only, the additional mode
`WOKKER_EMPLOYEE_AUTH_DIRECT_ENABLED=1` requires all of:

- `WOKKER_EMPLOYEE_AUTH_DIRECT_HOST`: exact DNS name matching the TLS certificate.
- `WOKKER_EMPLOYEE_AUTH_DIRECT_DB`: exact database.
- `WOKKER_EMPLOYEE_AUTH_DIRECT_ROLE`: exact dedicated employee-auth login, not the primary runtime login.
- `WOKKER_EMPLOYEE_AUTH_DIRECT_CA_FILE`: absolute trusted CA PEM file.
- `WOKKER_EMPLOYEE_AUTH_DIRECT_CA_SHA256`: independently verified digest.
- Existing `WOKKER_EMPLOYEE_AUTH_DATABASE_URL`: dedicated login, same hostname/database,
  explicit port 5432, `sslmode=verify-full` and no other query options.

The primary `WOKKER_DIRECT_DATABASE_VERIFY_FULL=1` target must independently
qualify, including `RUN_MIGRATIONS=false`; hostname, database, port and CA digest
must match. The new mode never opens a public database port and does not provide
a tunnel. Use a private local DNS alias covered by the server certificate. The
existing provider branch remains the default while the primary is not in its direct mode;
partial custom pins fail closed. Once the primary is direct, enabled employee auth
must explicitly qualify its own direct mode; the old provider must not receive
campaign traffic for the restored database.

Custom sync physical connections use verified temporary CA snapshots and disable
GSS replacement for TLS. The async SSL context trusts only the pinned CA. Both
require actual backend TLS, exact current/session role and database, expected
PostgreSQL major and writable primary. The existing exact role ACL/catalog audit,
trigger hash, sync/async identity equality and campaign lease audit remain mandatory.
Wrong pins, ambient libpq overrides, or configuration drift deny the campaign lease;
no fallback to the legacy role while campaign is enabled. Reconfiguration requires
a coordinated process restart.

The isolated test provisions synthetic roles and exercises actual TLS PostgreSQL16/17
startup, both pools, campaign routing, ACL drift, plaintext rejection and restart
rollback behavior. This is not authorization or proof of actual VPS role ownership,
privileges, TLS DNS/CA, production data migration, backup, workload, or campaign
activation. Keep the feature OFF pending the separate owner-approved cutover plan.
