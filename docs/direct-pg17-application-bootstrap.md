# Direct PostgreSQL 17 — application bootstrap rehearsal (not a migration)
 
Test-only candidate. No production settings, scripts, credentials, data,
database role, schema, VPN, DNS, server, or deployment are changed.
 
The existing `app.run_migrations()` at the reviewed revision executes
86 distinct checked-in SQL files plus inline DDL in one transaction protected
by the application's advisory lock. No explicit CREATE EXTENSION, CREATE
SCHEMA, CREATE ROLE, Supabase auth/storage reference was found in that exact
startup file set. It creates a synthetic first owner only if users is empty.
This does not describe the separately provisioned private worker schemas
or the live database's extensions, role graph, owner/ACL/RLS state.
 
The disposable PostgreSQL17 workflow tests:
 
1. A distinct non-superuser operator gets only CONNECT and public schema
   USAGE/CREATE for the empty fixture, runs existing app migrations twice,
   independently checks ownership/aggregate schema/extension counts.
2. A separate `wokker_legacy_runtime` login has no database ownership,
   database CREATE, role memberships, elevated flags or public schema CREATE.
   It receives explicit small table/column/sequence privileges **only for
   the tested routes**. These grants are not a complete production manifest.
   The owner credential is not passed to its process. Existing public
   function EXECUTE defaults are revoked in the disposable fixture, not
   changed in production.
3. With existing `RUN_MIGRATIONS=false`, both actual primary pool entry
   points use the runtime login. The registered app runs through aiohttp
   startup/cleanup contexts and readiness, actual admin login and restaurant
   write/read, Control login + versioned template write/read, separate
   Sales login/read and logout. No authorization bypass or provider workers.
   Python DNS/socket access is loopback-only; native DB endpoints are fixed
   disposable loopback URIs. The application top-level `main()` also starts
   workers and is intentionally not invoked by this role-scope test.
4. Database role checks and rejected DDL, unrelated table/private-schema read,
   and SET ROLE prove the selected boundary. The scope does not demonstrate
   every route, job, trigger, or production ACL. Separate TLS tests belong
   to the direct connection candidate and are not reimplemented here.
 
## Before an actual migration — HOLD
 
Inventory only authorized metadata first: PostgreSQL version/encoding/
collation, extensions and versions, schemas, object ownership, membership,
grants/default ACL, RLS policy/force state, SECURITY DEFINER ownership and
definition hashes, triggers/functions, sequences and publication/replication
dependencies. Check whether managed Supabase auth/storage/realtime/vault/
extensions/provider roles are in use or dependencies from WOKKER objects
exist. Do not copy managed system schemas blindly; preserve actual required
objects and authorized role mapping, not provider internals. A plain PG17
fresh bootstrap of public routes does not prove a restored legacy database,
or extension/managed-schema compatibility.
 
The separately authorized application-schema migration must preserve its own
object ownership and role membership/ACL/RLS, verified private-schema
guard/claim/receipt fences, exact sequence next-values, foreign keys,
extension versions and supported restore ordering. Do not discard ownership
or ACL with broad restore flags as an unreviewed shortcut. Separate operator
bootstrap and role creation from unprivileged application runtime. Rehearse
against an isolated target with full scoped data consistency and backup/restore
verification before a maintenance window. Never send/replay worker queues
during migration; all dedicated Yandex, iiko review/admission, notification,
attendance and remaining service paths require independent verification.
 
Before release ensure a clear recovery/rollback boundary and explicit owner
approval for any original/new server mutation. Nothing in this test
authorizes credential switching, data movement, or a production cutover.
