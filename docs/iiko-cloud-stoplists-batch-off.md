# OFF cloud stop-list source qualification

Stacked after #823. Dedicated iikoCloud access-token payload uses apiLogin,
never Sales appId/clientSecret/apiKey or roster credentials. Official bounded
paths: /api/1/access_token, /api/1/organizations, /api/1/terminal_groups,
/api/1/terminal_groups/is_alive, /api/1/stop_lists. Existing strict parsers and
snapshot contract reused. Every request is a separate committed shared account
permit, no second adapter lease, no retries after unknown, no redirect, fixed
HTTPS host, 15s total timeout, 4MiB uncompressed JSON cap. Credentials live only
in environment and token in local batch. No names endpoint chosen until separately
qualified. No actor, freshness or source completeness inferred from isAlive.

Owner-provisioned grant additionally binds dedicated login and exact configured
plan to the same account UUID/revision via separate HMAC columns and owner
verification. Owner must prove the distinct credential's actual quota relation,
not assume equality. No row or roles provisioned. Review-only SQL creates new
schema; existing installations need separate reviewed migration, not startup DDL.
Runtime role has no write access to new grant columns. Plan env JSON keys:
organizations (pairs of provider organization UUID, WOKKER restaurant key),
groups (pairs of organization UUID, group UUID), valid_until (aware ISO datetime).
Exact bytes HMAC approved by owner; duplicate org/point, unknown group, revoked
grant, scope change, missing credential, unavailable DB => no provider access
or no further calls. First entry validates exact account/role/ACL before HTTP.
If ordinary configured pacing is longer than the existing short preclaim wait,
the batch refuses rather than bypassing safety. No quota values assumed.

Manual operator preflight: python -m utils.iiko_stoplists_cloud (requires
WOKKER_IIKO_SHARED_ADMISSION_ENABLED=1 and WOKKER_IIKO_STOPLIST_CLOUD_READ=1,
approved account/grant, dedicated TLS DSN, config/key; defaults OFF).
Output counts and fixed status only, no business writes or Telegram. Admission
ledger is intentionally mutated to enforce shared quotas. Internal acquire()
returns the same sanitized Snapshot contract as the existing #819 read pipeline,
but never a FreshnessProof. Source verifier, real key/account/permissions,
budget, production scheduler/store/ACL, mappings/recipient and receipt proof
remain activation prerequisites. No production calls, deployment, scheduler
registration, Telegram, migration, or role creation by this code.

Disposable PG mocks 18 organizations in five exact calls, wrong key and plan
no HTTP, shared 429/unknown block Sales, no retry. Real provider not called.
