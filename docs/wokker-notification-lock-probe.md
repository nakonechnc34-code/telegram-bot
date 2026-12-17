# Synthetic PostgreSQL row-lock probe

Test only: owner-definer function with a static, fully qualified SQL statement,
fixed trusted search_path, revoked PUBLIC EXECUTE and narrow caller permission.
It returns only a boolean. Synthetic guard requires exact event/account/session,
generation, active lease, allowlisted source and current consent. The worker
cannot update employees or delete sessions; concurrent consent changes conflict
only until transaction close. No provider, token fields, migrations or actual
deployment connection are used.

This proves a technical privilege boundary, not a notification grant. The
fixture owner is the disposable CI schema owner; do not copy it to runtime.
A production design must use a reviewed NOLOGIN owner with only necessary
column ACL, trusted schema ownership and no user-accessible function, bound
event or deliberately opaque capability, audit and session expiry, strict
grant revalidation, and domain recheck in the same short transaction. No locks
may be held across provider calls. If those properties are not demonstrated,
continue to use the current route transaction for authorization and keep the
external worker off; don't add broad UPDATE on personnel or sessions.
