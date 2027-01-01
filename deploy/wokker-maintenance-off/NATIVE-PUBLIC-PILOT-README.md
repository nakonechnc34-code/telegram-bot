# OFF future native owner proxy, not the live status file
Exact current #1048 Caddyfile.public remains installed and branded 503.
This independent Caddy 2.6.2 candidate uses the same canonical domain/TLS
service configuration, static root and restrictive static CSP for fallback
only; native route preserves its own CSP/form policy. Native route list
explicitly desktop owner-only, no employee/mobile/Sales route in this
candidate until respective verified mount. Unknown paths preserve 404/405.
Upstream not available produces original static 503 on reads and fixed
503 on POST, no fake login or cookie.

Never use this candidate against current #1051 private 0700 Unix listener.
Requires separate approved proxy-group public mode (no TCP upstream,
actual DynamicUser peer UID validated with SO_PEERCRED), public path
allowlist and client-IP rate limiting; Caddy header is only used for
rate-limit identity after exact proxy peer verification, never auth/scope.
Caddy sets verified-client header from its direct remote host and removes
standard forwarded identity headers after default addition; upstream still
validates native cookie/Host/Origin. No login password/secret in Caddy
configuration or access log. Existing stock Caddy 2.6.2 lacks external
rate-limit plugin; do not install one; application adapter required.
No retries for auth. Retain original Caddyfile and exact service state;
validate candidate and test private first, then separate approved swap with
immediate rollback to exact static 503. No public activation in this PR.
