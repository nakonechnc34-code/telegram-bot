# Direct PostgreSQL legacy pools (OFF)
 
The old general-purpose primary sync and async pools use `DATABASE_URL`
and may currently connect through Supabase. The existing verified-Supabase
mode is untouched. A separate default-OFF compatibility path permits only
an explicitly approved direct PostgreSQL DNS endpoint:
 
- `WOKKER_DIRECT_DATABASE_VERIFY_FULL=1`
- `WOKKER_DIRECT_DATABASE_HOST` exact DNS hostname (not IP, not a provider pooler)
- `WOKKER_DIRECT_DATABASE_PORT` exact port; no default
- `WOKKER_DIRECT_DATABASE_DB` exact database
- `WOKKER_DIRECT_DATABASE_MAJOR` exact major (16 or 17; target migration must pin 17)
- `WOKKER_DIRECT_DATABASE_CA_FILE` absolute protected CA PEM path, no symlink
- `WOKKER_DIRECT_DATABASE_CA_SHA256` independently verified exact file digest.
 
`DATABASE_URL` must specify this host, port, DB, exact dedicated login
`wokker_legacy_runtime`, credential and `sslmode=verify-full`. Supply credentials
only through the approved deployment secret store; never in this document,
logs, chat, source code, or a command transcript. Protect the CA path and
parent directory from writes by untrusted principals. Both drivers require
TLS 1.2+, certificate/hostname verification, and reject unknown DSN options
or libpq environment overrides. The existing Supabase strict mode and direct
mode cannot be active simultaneously. Failed qualification never falls back
to the old provider or unverified TLS. No network use if configuration fails.
 
Every new physical connection independently attests current/session principal,
database, major, primary backend, negotiated backend TLS via `pg_stat_ssl`,
and read-only attestation transaction. The exact runtime login may not be a
database owner, superuser, role/database creator, replication or BYPASSRLS
principal, have database-level CREATE, nor have any incoming or outgoing\nrole membership. Existing minimum object-level grants are separately rehearsed.\nNo role is granted by this module.
A different migration/bootstrap login must be operated separately. Direct mode\nrequires the existing explicit `RUN_MIGRATIONS=false` startup switch; absent,\ntrue or malformed values forbid direct connections. Other modes are unchanged.\nThe operator must bootstrap the exact schema and upload paths separately. A verified
connection does not prove complete application object ownership or ACL/RLS,
nor the behavior of startup DDL. It must remain OFF until an actual isolated
schema bootstrap, app start and full runtime role ACL rehearsal pass. Do not
grant broad privileges to make an incomplete migration pass.
 
This does not retarget any dedicated Yandex, notification, iiko admission,
attendance or other principal/DSN. Each requires independent inventory, scoped
permissions, TLS, migrations/ACL/RLS and worker quiescence. It provides no
data copy, production backup, replication, DNS/firewall change, server
provisioning, scheduler or cutover. No automatic replay of interrupted writes.
 
Existing sync and async pool sizes and asyncpg statement cache behavior are
preserved. Tests use disposable PostgreSQL16/17 with a separate synthetic
runtime login and local certificate DNS aliases, test incorrect CA/hostname/
role/major/ownership/membership in both drivers plus actual pool entry points.
They do not attest the future server, production credentials, provider identity,
existing data, application schema, or migration success.
