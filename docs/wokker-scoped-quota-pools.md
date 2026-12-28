# Scoped login / POST quota pools — OFF

Existing shared flags stay OFF by default. When shared is explicitly selected,
each limiter now uses only its own direct scoped DSN, role and database:
`WOKKER_LOGIN_QUOTA_DSN/ROLE/DATABASE` and `WOKKER_POST_QUOTA_DSN/ROLE/DATABASE`.
Credentials must be provisioned separately with verified TLS and exact endpoint;
no fallback to global DB_URL, no SET ROLE, no DDL. Each uses maximum 4 connections
per process (8 total); budget before enabling. The two roles must be distinct.
Runtime rechecks role/session identity, PG17, prohibited capabilities/memberships,
own two tables and FORCE-RLS, exact effective table grants/no grant options,
and no access to the other quota tables before a reservation. Missing, wrong,
privileged, unavailable or changed settings fail closed. Keep configuration
immutable for lifetime and restart after approved rotation. Authentication and
handler transactions remain independent and use their existing connection path.

Fresh #765 installer and roles precede activation. Before enabling, verify
all other schema/table/column/function/default PUBLIC privileges and existing
owner dependencies on a restored database; checking these on each request
would be broader and expensive. Verify operator role and policy definitions
as in #765; no claims that actual live role or current DDL is suitable.
Run isolated two-process route rehearsals, missing/privileged/wrong settings
and both quota types under separate direct roles, plus traffic-free 60s
cutover and actual ingress/provider proof. No fallback even if both flags ON.
Cleanup only closes dedicated pools, never global pool. No production changes.
