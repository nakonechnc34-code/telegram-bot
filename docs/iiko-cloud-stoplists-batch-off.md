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
read-only key with the exact selected organizations and Data: stoplists access; if provider issues only one company key, see the distinct opt-in below.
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


## Explicit same-company-key and creator ADMIN-only review (OFF)

The provider may issue only one organization/company API key. A separate
WOKKER developer app is still useful (separate appId/clientSecret); it does not
isolate provider per-key limits. Default remains strict: reuse of a locally
known Sales/roster key is refused. No independent-key promise. Only after owner
approval of the exact common-key scope and all known WOKKER consumers should
WOKKER_IIKO_SHARED_ADMISSION_COMPANY_KEY_MODE=1 be considered. It requires the
shared admission flag too; inconsistency refuses legacy Sales/roster HTTP.

The owner grant is one account/revision with `credential_fingerprint` for the
Sales full credential, `roster_credential_fingerprint` for roster full credential,
and existing cloud full v2 fingerprint + exact plan hash. `company_key_fingerprint`
is a domain-separated key-only HMAC under the same owner binding; all three
lanes must match it, plus immutable owner `company_key_verified` true. Separate
app credentials/token registries remain isolated. Existing strict installations
without the new columns remain strict; an opted-in grant cannot be used by a
strict-mode caller. Owner computes values inside authorized secret environment,
never writes actual app secrets/keys to SQL, source or chat. All ordinary WOKKER
Sales/roster processes and manual probes must be rolled to compatible shared
admission and old direct callers stopped before a single source request. Public
source audit found the existing Sales transport and roster transport: external
integrations outside WOKKER cannot be fenced by this database. Use measured
conservative budget; 429 holds all known lanes, no automatic retry after unknown,
no load testing, no guaranteed five-minute polling. No source/caller mode ON in
this PR.

Same-owner Supabase PostgreSQL 16+ alternative to strict zero-role-membership:
`WOKKER_IIKO_SHARED_ADMISSION_CREATOR_ADMIN_ONLY=1` and owner grant column
`creator_admin_only=true` are separate explicit consent and default OFF. Requires
exact non-super database-owner/CREATEROLE login postgres; two dedicated new
roles, owner NOLOGIN NOINHERIT, runtime LOGIN NOINHERIT, both no elevated
role flags. Each may retain exactly one bootstrap (OID 10) granted membership
by postgres with ADMIN only, no SET or INHERIT, no extra or reverse edges. No
direct creator gate USAGE/CREATE/table grants, no owner/runtime legacy table,
column, schema CREATE or external SECURITY DEFINER access across non-system
schemas, including PUBLIC grants. API role grants on the new gate objects are
explicitly revoked. Strict default still rejects any memberships. Do not waive
a reported unrelated legacy ACL or revoke it automatically.

This is not isolation from the existing powerful postgres administrator: the
retained ADMIN option permits future deliberate temporary SET grants. The owner
and runtime are not orphaned. To first provision or rotate, the authorized
creator grants itself temporary SET owner (ADMIN FALSE/INHERIT FALSE/SET TRUE,
GRANTED BY postgres) in an explicit transaction, performs only exact approved
grant changes, and revokes that exact grant before commit. An exposed temporary
SET membership fails shared runtime attestation. Rollback restores prior grant
and membership. No arbitrary data-role memberships; runtime connects as its
own LOGIN (current_user=session_user), never via SET ROLE from the legacy app.
The existing review-only SQL creates just the gate schema, three tables and
exact policies, not role creation or a live grant. The separate synthetic
PG16/17 test rehearses the sequence, rollback and hostile legacy permissions.
Secure runtime password provisioning and separate TLS DSN require an authorized
control plane; do not put real passwords in SQL Editor statements or tool logs.
If the connector cannot furnish a separate login safely or actual role/ACL
attestation fails, do not install/activate. No actual provider requests, DB
mutation, app environment change, creation of roles or credentials occurred here.


### Owner chooses existing attendance integration for stop-list reads

No new app or key is assumed needed. In the actual existing service with
source OFF, the operator may run the identity-only command
python -m utils.iiko_stoplists_owner_preflight --credential-relations
It returns only booleans/null for presence and equality of the existing Sales
and roster credentials (same apiKey and same full app credential). It does not
return values, hashes, IDs or provider claims; permission remains unknown.
This command needs an authorized execution method in that service, not a
Supabase SQL query or a new unauthenticated web endpoint.

If both existing integrations use the same company key and the owner confirms
read-only stop-list scope, choose explicit WOKKER_IIKO_STOPLIST_CLOUD_REUSE_ROSTER=1
with AUTH_VERSION=v2 and COMPANY_KEY_MODE=1, no dedicated v2 or v1 login env.
The separately approved cloud credential HMAC still binds the exact attendance
credential and immutable stoplist plan; owner grant cloud_reuses_roster_verified
must be true and its full credential must match the roster lane fingerprint.
Every source batch gets its own gated token rather than reusing a cached roster
token. A later attendance secret/key rotation or owner grant mismatch refuses
before any provider call. If Sales uses a different key, this one-row common-key
mode refuses rather than coerce it; a separately reviewed roster+stoplist-only
account/lane and independent provider-limit qualification or confirmed retirement
of attendance must precede further activation. No existing environment flags or
credentials were changed and no identity check was run against real secrets.


When no authorized runtime shell is available, a separately approved temporary
WOKKER_STOPLIST_SOURCE_IDENTITY_DIAGNOSTIC=1 may expose the same identity-only
report inside the existing stoplist admin screen (requires existing draft admin
and saved-plan persistence flags, desktop portal same-origin superadmin session
and current owner DB recheck in read-only transaction). The existing authenticated
POST read operation needs only an empty body; no values or hashes accepted or
returned, no-store, fixed booleans/null, permissions unknown. Flag OFF removes
the capability and button; withdrawal during the check suppresses response.
Never enable this diagnostic as a source-worker flag, and remove it after the
approved check. Tests use synthetic values only.


### Both-lane preflight and explicitly pinned Supabase session pooler (OFF)

For the owner-approved same company key and reused retired attendance app, use
`python -m utils.iiko_stoplists_owner_preflight --common-grant-off` or the
same existing owner-only admin page under temporary distinct
`WOKKER_STOPLIST_COMMON_GATE_OFF_DIAGNOSTIC=1`. Both normal shared-admission
and creator/company modes must remain OFF; proposed creator/company mode is
only supplied to a read-only repeatable-read inspection, not applied to
process environment or request handlers. The exact Sales full credential,
roster/cloud full credential, common key, plan, role/ACL and owner grant are
checked in one database snapshot. Zero provider calls or permit mutations.
A verified/inactive grant is not authority to switch Sales or publish. Do not
enable source, schedule or Telegram while this operator test is active.

Official Supabase session mode uses custom login `ROLE.PROJECT_REF` and port
5432; transaction mode deliberately refused. Set both
`WOKKER_IIKO_SHARED_ADMISSION_POOLER_HOST` (exact copied Supabase Connect
Session pooler host) and `WOKKER_IIKO_SHARED_ADMISSION_POOLER_PROJECT_REF`
(confirmed project ref) only when that independent login is provisioned.
The DSN must contain that exact host/login, `sslmode=verify-full` and
`sslrootcert` for the provider's separately trusted certificate. No
host address override, multi-host, wrong project, or transaction fallback.
Server SQL still asserts current_user=session_user=wokker_iiko_gate_runtime
and full separate grants/roles. Existing direct role DSN is unchanged when
both pooler vars absent. Real network, TLS and provider are not tested by
synthetic fixtures; see official [connection](https://supabase.com/docs/guides/database/connecting-to-postgres)
and [TLS psql](https://supabase.com/docs/guides/database/psql).

Do not put SQL with a plaintext password or sensitive SCRAM verifier in
the SQL Editor, issue tracker, chat or logs. Secure one-time privileged
provisioning must be separately reviewed and authorized; this patch
adds no credential entry, startup hook, DDL, or write route.

Optional independently OFF `WOKKER_STOPLIST_OPERATOR_TLS_DIAGNOSTIC=1`
in the same owner page checks actual `DATABASE_URL` without exposing it.
It will not connect unless exact approved project/host (direct db host or
session pooler only), port 5432, database, postgres identity, verify-full and
trusted CA file + separately approved SHA256 match. Configure the nonsecret
`WOKKER_IIKO_SHARED_ADMISSION_CA_FILE` and `WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256`
only after copying the official Supabase CA and verifying its fingerprint.
One fresh read-only connection checks both libpq and server-side TLS plus
current/session role, PostgreSQL version and exact database owner/CREATEROLE.
It returns booleans only. A transaction-pooler, absent CA, wrong role, or
unreachable endpoint is a hard operator blocker; no fallback or legacy DSN
change. Do not treat successful read-only transport check as DDL authorization.

### Separately approved stage/one-attempt provisioning candidate

Do not enable this merely because the common-key identity matches. Exact
`docs/sql/iiko-shared-admission-stage-review-only.sql` is an explicit transaction
for the reviewed non-super postgres DB owner. It creates only the three gate
tables, two NOLOGIN roles and immutable stage schema digest. It refuses existing
objects, unsafe public/legacy permissions or extra membership; no passwords or
grant rows. Stage and subsequent transition need separate owner approval.

One-time deployment approval identifier, exact revision and <=20 minute expiry:
`WOKKER_IIKO_GATE_PROVISION_ONCE` (new operation UUID),
`WOKKER_IIKO_GATE_PROVISION_APPROVED_REVISION`,
`WOKKER_IIKO_GATE_PROVISION_APPROVED_PLAN_SHA256` (exact separately approved raw plan bytes),
`WOKKER_IIKO_GATE_PROVISION_UNTIL`. Set explicit measured safe
`WOKKER_IIKO_GATE_PROVISION_ACCOUNT_SECONDS`, `_BUCKET_SECONDS`,
`_LEASE_SECONDS`, `_LEDGER_LIMIT` only with owner-approved quota evidence.
Use the same runtime DSN secret (random >32 character password) and independently
validated plan/key/binding/CA. The installed actual DATABASE_URL must already
pass owner transport qualification; never replace/simplify legacy Sales DSN
to make it pass. No source/shared/creator/company flag may be ON.

The optional startup context is OFF absent an explicit operation UUID and does
not block app readiness. It reserves a nonsecret persistent /data marker by
exclusive create and fsync before DB connection, then uses a fixed advisory
lock and exact staged catalog digest/role/membership/legacy ACL checks. It
creates one inactive grant and exact buckets in a single transaction with
the runtime role LOGIN transition using libpq's SCRAM verifier (no plaintext
SQL). It will not proceed with obvious statement/DDL logging enabled. Hosted
database audit policy is not proved by the app; the verifier remains sensitive.
No raw error, verifier, HMAC, IDs or secret are printed. On any attempted
failure or uncertain commit, the marker prevents automatic replay; reconcile
owner-side before separately authorizing a new UUID. Successful attempt is
not activation; independently verify runtime TLS/ACL and both grants, then
remove provisioning flag, expiry, approval and quota inputs. Keep nonsecret
attempt marker only as required for reconciliation/audit, remove it only
after the operation is closed and no retry can occur. Password rotation,
recovery, existing account modifications and enabling either source are
not in this candidate and require separate reviewed owner action.

If current DATABASE_URL fails strict operator proof (for example it uses
transaction port 6543 or sslmode=require), do not edit the existing variable.
After explicit separate approval to reuse the existing postgres credential
for the same pinned project, the owner may enable only
`WOKKER_STOPLIST_DERIVED_OPERATOR_TLS_DIAGNOSTIC=1` for one read-only proposal.
This separate button constructs an ephemeral DSN internally from the existing
credential, only on the exact same pinned host/project/db/user: direct
host/project with port 5432, or exact same Supabase session-pooler host and
project-suffixed postgres login. Existing pooler port 6543 may be explicitly
converted to 5432. The derived connection requires verify-full and the
separately approved CA; no fallback or different host, no hostaddr/options/
service/multi-host/credential export. Legacy env and ordinary app connection
remain unchanged. The owner-only result is booleans, not the derived DSN.

For the one approved provisioning attempt only, explicit
`WOKKER_IIKO_GATE_PROVISION_DERIVED_OWNER=1` selects that strict derived connection;
absence means the already-qualified existing strict DATABASE_URL only. Invalid
mode or derivation never tries the other route. The separate diagnostic
does not authorize provisioning. After completion remove both flags and the
provisioning inputs. If exact current host/project cannot be proved, stop;
manual separately approved operator DSN is a different security review.

For the official public Supabase root certificate, no Data upload is required.
The current installed repository already bundles only the public CA obtained from the official Supabase
[connection guide](https://supabase.com/docs/guides/integrations/build-a-supabase-oauth-integration/database-token-access-for-trusted-partners)
and official download URL. Explicit `WOKKER_IIKO_SHARED_ADMISSION_CA_FILE=bundled`
and `WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256=700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7`
select its existing fixed module-relative `certs/supabase-prod-ca-2021.crt` path (production Docker build already verifies the same hash and chmods 0444); the separate runtime DSN may explicitly
use `sslrootcert=bundled`, resolved privately to this validated immutable file
before connection. No guessed container path, no startup CA fetch, no fallback.
Wrong hash, selector, missing or writable file, or other DSN CA path refuses.
Certificate rotation requires separate reviewed replacement and explicit pin.

The derived owner diagnostic reports only a fixed allowlisted reason and the
existing four boolean stages; no raw host, DSN, role name, exception message,
credential, certificate path, value, SQL or token. It distinguishes rejected
legacy parameters, nonmatching pinned endpoint, unqualified CA, inability to
establish TLS/auth/network (not guessing which), client TLS verification,
read-only transaction, explicit backend pg_stat_ssl=false, unavailable backend
TLS proof, and operator role mismatch. A pooler frontend TLS connection does
not prove backend TLS; explicit false remains a hard stop, not permission to
change global SSL enforcement or legacy connection. No provider/DDL calls.
The original operator transport diagnostic remains unchanged.

### Standalone direct transport feasibility (separately OFF)

If the existing shared pooler reports backend `pg_stat_ssl=false`, do not
toggle global SSL enforcement (it disconnects all shared-pooler clients),
alter DATABASE_URL, buy IPv4 or weaken verification. The official direct
endpoint is IPv6 by default; Amvera egress compatibility must be proved
from its own runtime, not inferred from another computer.

After separate approval only, exact pinned
`WOKKER_IIKO_SHARED_ADMISSION_DIRECT_HOST=db.<approved project ref>.supabase.co`
and `WOKKER_STOPLIST_DIRECT_TLS_DIAGNOSTIC=1` expose an owner-only button.
The existing project ref and approved CA pins remain required. It resolves
only that exact direct hostname/5432, chooses one public address (prefers IPv6),
and attempts one bounded TCP connection, fixed PostgreSQL SSLRequest and
hostname-verifying TLS handshake. It never sends a StartupMessage, username,
password or SQL and does not read DATABASE_URL. No fallback or automatic retry.
Only fixed reasons, address-family and booleans are returned; no raw host/IP,
error, credential or certificate values. A successful TLS handshake is just
network feasibility: it does not prove a PostgreSQL login/role, backend
authorization, grant, iiko permissions, or publication readiness.

Official sources: [Supabase SSL enforcement](https://supabase.com/docs/guides/platform/ssl-enforcement),
[pooler backend TLS behavior](https://supabase.com/kb/troubleshooting/pg_stat_ssl-shows-ssl-false-when-connecting-via-the-connection-pooler-59edc3),
[direct connections](https://supabase.com/docs/guides/database/connecting-to-postgres),
[PostgreSQL SSLRequest protocol](https://www.postgresql.org/docs/17/protocol-flow.html).
The separate direct operator/runtime login and staged provisioning path stays
out of this draft and requires a distinct reviewed authorization; no live
direct test, provider request or DDL was performed here.

### Existing-pool TLS maintenance compatibility diagnostic (OFF)

The optional owner-only `WOKKER_STOPLIST_LEGACY_TLS_DIAGNOSTIC=1` checks the existing primary sync/async pools in read-only transactions; it does not open a new DSN, print credentials, send data to iiko, change a setting, or enable this integration. The configured and libpq effective SSL modes are restricted to fixed enumerations. `ConnectionInfo.ssl_in_use` reports the existing libpq client TLS state; asyncpg's public interface does not expose a negotiated client TLS indicator, so that field is explicitly unverified. PostgreSQL `pg_stat_ssl` is the server-side leg; names of database/principal are compared internally but not disclosed. Matching names do not prove physical cluster identity. Do not equate TLS encryption with certificate/hostname verification or assume graceful reconnect.

Supabase shared-pooler enforcement affects both legs and disconnects all pooled sessions. A planned window independently requires inventory of all clients, explicit compatible SSL mode and CA verification, provider token-access status (rollback dependency), current service health and review-send receipts, and a tested recovery/rollback plan. No global setting changed by this PR. Disposable PG tests terminate only their own exact fixture connections; a safe read can recover after a possible stale checkout error, but this proves no automatic replay of interrupted mutations and no actual Amvera/provider reconnect. A maintenance decision and activation remain separate.

### Proposed verified legacy pool mode (OFF)

Separate startup flag `WOKKER_LEGACY_DATABASE_VERIFY_FULL=1` is default OFF; do not activate before separately approved maintenance. The existing `DATABASE_URL` is untouched. Its exact approved pooler host, project-qualified postgres role, DB and current port (5432 or 6543) are preserved; the current credential stays in process memory. Unknown DSN options, environment overrides, changed endpoint or unapproved CA cause a fixed rejection, never a fallback. Both primary WOKKER and Sales pool constructors use explicit verified TLS in the proposed mode. Existing Yandex, notification and attendance settings are untouched.

First separately authorize and enable only `WOKKER_STOPLIST_LEGACY_TLS_STRICT_PREFLIGHT=1` in the already-enabled owner compatibility panel. The existing owner is rechecked, then one bounded read-only connection with each driver is attempted against the exact existing endpoint/port, using the existing credential and the reviewed CA. Successful strict SSLContext connection demonstrates async client-to-pooler certificate/hostname verification, not the backend TLS leg. Result contains fixed readiness booleans and backend TLS states only; no secrets, source request, schema write or existing pool replacement. If it refuses or either connection fails, keep startup mode OFF. Actual strict startup and global enforcement are separate approvals; the latter also requires complete external client compatibility, token-access state and recovery plan. Do not equate proposed preflight with production readiness or guarantee uninterrupted recovery. The synthetic TLS fixture runs only on disposable PG16/17 and explicitly rejects wrong certificate hostname. Interrupted requests are never automatically repeated; tests demonstrate only safe read recovery.

### Narrow provider extension metadata ACL qualification (OFF)

The creator-admin-only stage and every corresponding gate verification continue to reject all external application relation privileges and callable external SECURITY DEFINER functions. A narrowly verified exception exists only for `extensions.pg_stat_statements` and `extensions.pg_stat_statements_info`: each must be a view, an actual member of the named `pg_stat_statements` extension in that exact schema, owned by that extension's owner, with owner-granted PUBLIC SELECT but no other PUBLIC permission or grant option. Neither dedicated gate role may own the view, have a direct relation grant, any nonempty explicit column ACL, other effective table permission, or schema USAGE/CREATE. Existing exact role-membership checks remain mandatory. Unrelated grants to roles not held by either gate role are not altered. The only inherited privilege accepted is the inaccessible PUBLIC SELECT metadata bit. Any drift fails closed, including a same-named ordinary view, schema access, direct/column grants, or another relation. No extension view contents are queried. No provider grants are revoked.

The disposable PG16/17 tests create the actual extension, prove the restricted stage can install and provision only an inactive grant, and intentionally fail/roll back when a fake view or schema permission appears. This is separate from TLS, production DDL, credential provisioning, source activation and publication approvals.
