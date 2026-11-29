# CONTROL security boundaries 3.2

Server sessions carry a client kind; mobile sessions allow only execution, assignment, reports and own correction evidence. Desktop sessions cannot execute checks or submit corrections. Guest login always issues a mobile session. Restaurant and object checks are independent of screen width. Users with desktop administrative credentials can still explicitly authenticate via the desktop endpoint from any device: viewport and user agent are not trustworthy hardware identity. Enforcing physical device restrictions would require managed device identity or an external access policy; this release does not claim that.

User changes to password, login, position, restaurant, administrative flags, dismissal, or permissions delete CONTROL sessions transactionally. Session creation locks the current user row and checks credentials against the verified snapshot. Subsequent requests recheck current rights. An in-flight operation already authorized before revocation may still finish; do not claim instantaneous cancellation.

Guest access remains limited to own checks, reports and photo evidence. Names/IDs are excluded from general reports; free text or photo content can still contain identifying details. Do not put personal identifiers in audit evidence.

No production data or live sessions changed in this development branch. Migration is additive and idempotent, with a rollback-only synthetic PostgreSQL test. Release requires latest CI, actual role-based browser scenarios and isolated database checks.