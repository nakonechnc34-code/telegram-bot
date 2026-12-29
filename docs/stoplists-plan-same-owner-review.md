# Explicit SQL Editor fallback — OFF plan drafts only

Preferred independent operator procedure remains unchanged. This alternate
procedure requires explicit owner acknowledgement that the SQL Editor and
existing sync/async app share the same **non-superuser postgres database
owner**, with CREATEROLE/CREATEDB/BYPASSRLS/REPLICATION/INHERIT. No independent operator separation
can be asserted. Existing postgres authority includes ability to re-grant its
intrinsic new-feature admin-only grants; this is not least-privilege for the
entire application credential. The new route uses its existing one-transaction
SET LOCAL ROLE writer, forced actor RLS, exact scope locks and CAS. No extra
legacy rights, login, password, database or API privileges are granted.

Only after current live read-only role/ACL/namespace attestation, independently
reviewed exact CI, recovery agreement, and explicit production DDL approval,
the whole `docs/sql/stoplists-plan-drafts-same-owner-review.sql` may be executed
as one reviewed SQL Editor transaction. Do not select individual statements, do
not remove pre/postconditions, do not retry failed/ambiguous completion without
read-only inspection. The script refuses existing storage/roles or unexpected
legacy access. It only creates the two NOLOGIN roles and private schema/table,
temporarily grants owner database CREATE and SET, then revokes both. The
automatic PG16+ creator admin-only memberships remain, without SET or INHERIT.
Writer's data-access membership is SET-only, with ADMIN and INHERIT false; the separate implicit creator ADMIN-only grant remains as stated.
The test's deliberate rollback demonstrates atomic additive DDL, not full
production backup or restore. Operator and client are the same identity; the
risk is explicit, never masked by this test.

Persistence, iiko collection, Telegram route/delivery and dispatch remain OFF.
After provision, read-only inspect exact roles, memberships, schema/table/column
ACL, forced RLS, no rows or legacy changes before any separate activation.
