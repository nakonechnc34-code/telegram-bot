# OFF cloud stop-list source qualification

Stacked after #823. Dedicated iikoCloud access-token payload uses a separately approved credential;
new integrations explicitly select official v2 (appId/clientSecret/apiKey),
never the existing Sales or roster credentials. Legacy v1 remains supported for
an existing exact grant only. Official bounded paths: /api/v2/access_token OR
/api/1/access_token (one, not fallback), /api/1/organizations, /api/1/terminal_groups,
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


## Independent v2 qualification (OFF)

Official [authorization](https://api.iiko.help/docs/concepts/authorization/) uses
three values; existing v1 apiLogin and v2 apiKey are the same type of provider
key. In iikoWeb an authorized administrator must create or confirm a dedicated
read-only key with the exact selected organizations and Data: stoplists access;
application appId/clientSecret come from the approved developer portal app.
No Enterprise change permission or webhook ownership is needed for reading.
Do not share secret values in chat, logs, repo, screenshots or query strings.
Install them only in the separately authorized service environment:

- WOKKER_IIKO_STOPLIST_CLOUD_AUTH_VERSION=v2
- WOKKER_IIKO_STOPLIST_CLOUD_APP_ID / _CLIENT_SECRET / _API_KEY
- WOKKER_IIKO_STOPLIST_CLOUD_PLAN (existing immutable exact org/group plan)

An owner-only provisioning step must compute fingerprints_v2(values, raw_plan,
binding_key), update the existing reviewed cloud grant via owner role, verify
scope/expiry/permissions and confirm actual quota policy. The complete v2
credential fingerprint is domain-separated; the legacy grant cannot authorize
v2. Mixed v1/v2 configuration and reuse of a locally known Sales/roster API key
are refused. A distinct credential in an isolated service still requires owner
confirmation of actual independence; the controller conservatively coordinates
with the shared gate, not claiming separate keys share a provider quota. Current
[limits](https://api.iiko.help/docs/concepts/rate-limits/) are per API key and
method group. No production load testing or automatic retries.

The operator command now prints only aggregates from one authorized batch:
provider_observed_at is the local time of receiving a response, not POS event
time; provider_empty_groups is only an explicit empty valid group returned by
Cloud; sleeping/offline/missing/malformed groups remain provider_unverified_groups.
Provider STOP and LIMITED entry counts are separate, not product-name mappings.
[Fetched stop-list semantics](https://api.iiko.help/docs/en/guides/stop-lists/)
allow reading on any plan and identify dateAdd as item-added time; terminal
[health](https://api.iiko.help/docs/en/guides/health-check/) identifies connection,
not POS snapshot freshness. No fresh POS proof is inferred; all groups remain
pos_freshness_hold_groups and publication_allowed=false even for explicit empty
Cloud groups. Stale locally received snapshots suppress even provider counts.
No menu lookup or modifier-name inference; the exact product/size ID lookup and
catalog authority are still separate qualification work. No route, send, source
schedule, production migration or provider call is enabled by this release.


## Owner preflight while source stays OFF

For an already saved WOKKER route, the owner need not re-enter Telegram,
restaurants or schedule. Use the saved authoritative restaurant keys; operator
once exports the independently checked selected keys into
WOKKER_IIKO_STOPLIST_OWNER_SELECTED_RESTAURANTS (a JSON list, not display
names), and prepares the exact approved org/group plan. Selection equality is
not a provider identity proof or a replacement for live owner role/route ACL.
If selected restaurants change, the earlier approval is no longer sufficient;
reconcile and review the exact mapping again (no silent auto-enrolment).

1. Authorized iiko admin opens [developer portal](https://api.iiko.help/portal/)
   and the approved application card for appId/clientSecret. In iikoWeb use
   Administration → Integrations → Cloud API Settings → Add integration
   (some versions: Integrations → API keys); restrict the dedicated key's
   connected organizations and permitted terminal groups to the approved set.
   See [authorization](https://api.iiko.help/docs/concepts/authorization/) and
   [Cloud API settings navigation](https://howto.iiko.help/article/project-iikoweb/customer-screen).
   Read permission only. Do not copy Sales/delivery keys or modify webhooks.
2. Technical operator uses secure service environment, not this public repo or
   chat. Preserve the existing shared gate schema and roles; configure dedicated
   v2 secret variables and exact plan/selection, with source flag absent or 0.
   No provider-call or schedule enablement is required for either check below.
3. Run **only** the OFF helper from the exact deployed code with secure env:
   python -m utils.iiko_stoplists_owner_preflight
   It validates local format, expiry and exact selection. It prints only counts
   and fixed statuses; no HMAC, IDs, DSN, credential or body; no DB connection.
4. If the owner has separately verified the iiko key's actual scope and quota,
   inspect the existing gate grant. Owner provisioning remains a separate
   authorized operation, not a feature of this command. Under existing owner
   role and explicit transaction, compute credential and plan HMACs using the
   exact private values with fingerprints_v2. First lock and verify the one
   exact account/revision row, owner/shared qualifiers and no active lease,
   held or unknown claim. For a previously unprovisioned cloud grant only,
   the owner may bind the two fingerprint columns and cloud_owner_verified=true
   with a parameterized UPDATE guarded by that row identity and prior
   cloud_owner_verified=false, checking exactly one affected row. Never overwrite
   an existing verified grant, modify Sales/roster fingerprint or limits, or grant
   runtime identity-column UPDATE; a change/rotation needs separate review and
   revocation. No actual UPDATE is executed by this helper or this PR.
5. Optional next command (one read-only DB inspection, no provider and no lock):
   python -m utils.iiko_stoplists_owner_preflight --verify-grant
   It reuses strict runtime role/ACL/RLS/owner and HMAC checks under verified TLS
   DSN and a read-only repeatable-read transaction. The result grant_matches
   means configuration matched at the instant of read, not authority to start.
   grant_busy/held/cooldown/inactive require separate handling. Missing schema,
   credential, wrong HMAC, extra ACL, role/DB error or source flag ON fails closed.
   No account/method/attempt mutations and no provider, Telegram or worker I/O.
6. Actual source permission, fresh complete POS evidence, product/size names,
   and a controlled authorized first provider qualification remain separate
   gates. Even a matching local/DB grant cannot enable sending, infer freshness
   or promise a five-minute SLA. No user secret revelation or actual provider
   operation was performed in this PR.
