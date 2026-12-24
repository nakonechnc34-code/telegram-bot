# Synthetic host-only inner TLS WebSocket probe

This is a diagnostic only, off by default. It neither collects Vendor data nor
opens any real operation, Telegram, DB connection, OAuth, remote shell,
generic tunnel or arbitrary forwarding. Existing HTTP routes, bearer/ACL,
ingress allowlists and production configuration remain unchanged. The earlier
local proof uses standard OpenSSL TLS 1.3 inside binary WebSocket frames across
a TLS-terminating proxy; this route only tests that same transport on the host.

## Independent approval required before any release or live settings
- Confirm exact candidate CI, actual current main and current deployment.
- No new port, domain, tariff or resource. Existing documented WebSocket
  support: https://amvera.ru/apiandbackendhosting
- The sole route is GET `/api/internal/vendor-transport-probe`, exact
  `wokkeruser.ru` host and `wokker-vendor-probe-v1` subprotocol. It returns 404
  unless explicitly enabled for a canonical UUID and UTC window of at most
  ten minutes. No query, cookies, origin, outer bearer or X-Token accepted.
  No trust in forwarded headers or IPs.
- One active connection, at most eight attempts per process/run, one second
  minimum spacing, four-second I/O deadline and connection close timeout.
  16 KiB frames, aggregate 64 KiB, 64 frames, 128-byte inner application
  messages. The private durable marker is atomically claimed **after**
  authenticated mTLS and before challenge. Restart cannot repeat a successful
  claim for the same run ID. Wrong authenticated heartbeat consumes the run.
- Mutual dedicated CA and exact certificate pins, TLS1.3 only, no session
  tickets. Only fixed synthetic challenge/heartbeat is transmitted. Client
  receives the encrypted challenge only after server verified client
  certificate and claimed marker. Server cert hostname is exact.
- No access logs with private keys, cert material, frame bytes or payload.
  Only fixed outcome classes; the server does not log the challenge.
  Existing public route request logging may show route name/status only.

## Approved host challenge procedure (do not execute from this document)
1. First release diagnostic code with all probe settings absent. Verify
   ordinary health/browser flows and diagnostic route remains unavailable.
2. On trusted local computer or controlled workspace, only when ready:
   `python -m scripts.vendor_inner_tls_host_fixture generate <new-private-dir>`.
   This creates two private JSON settings files (mode 0600 on POSIX) inside a
   private new directory. No keys are printed or stored in Git. Synthetic
   certificates expire in 30 minutes, gate valid ten minutes. Private CA
   keys are never persisted.
3. Separately approve provisioning exactly the entries from
   `server-settings.private.json` through the platform's protected secret
   settings; PEM entries are canonical single-line base64 values (not encryption) with strict decoded size/block validation. Do not manually wrap or edit them; never paste values in chat, logs, URLs, source code, or expose
   them to other services. Keep the separate client file local. Server
   certificate keys are loaded from private temporary files removed immediately
   after use. Validate actual application health after the authorized restart.
4. Within the ten-minute UTC window, run locally once:
   `python -m scripts.vendor_inner_tls_host_fixture check <new-private-dir>/client-settings.private.json`.
   Standard verified outer WSS and separately verified pinned inner mTLS are
   both mandatory. No redirect, no ambient proxy credentials, no fallback.
   Success is the fixed client result AND server log `Vendor inner TLS probe: passed`
   for the same approved time window. A 403/404 or timeout is failure/inconclusive,
   never authorization to relax transport security.
5. Immediately disable `WOKKER_VENDOR_INNER_TLS_PROBE_ENABLED`, remove all
   temporary probe settings (including public certs, pins and private key),
   and separately approve restart to clear in-process state/keys. Delete both
   local synthetic settings files after proof. Leave one-shot marker intact
   to prevent reusing its UUID. Verify ordinary health and disabled route.
   Rollback is removal/disable of these new independent settings and, if
   needed, previous approved code version. Existing Vendor bridge stays on
   its prior configuration.

No real reviews or observation credentials may be used. Even the host proof
would only prove end-to-end TLS over the existing WSS path, not production
data delivery or autonomous browser collection. A later separate implementation
must preserve old bearer/owner/territory/operation/limits and deduplication
gates, rate limit/concurrency, certificate lifecycle and security review.
