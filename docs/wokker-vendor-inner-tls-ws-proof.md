# Research: end-to-end TLS over an existing WebSocket ingress

This is an isolated test-only model, never imported or deployed by WOKKER.
No production routes, config, ports, domain, tariff, real data or credentials.

The official [Amvera backend product](https://amvera.ru/apiandbackendhosting)
documents WebSocket support on its usual HTTPS ingress, so an independent
TLS stream over binary WebSocket frames is an alternate hypothesis that
does not require the separate technical TCP domain blocked on 24 December.
[Python 3.11 SSLObject/MemoryBIO](https://docs.python.org/3.11/library/ssl.html#ssl.MemoryBIO)
is the standard OpenSSL transport-independent TLS API. The fixture uses
standard TLS 1.3, not custom cryptography, and never relies on X-Forwarded-Proto,
other ingress headers, or peer IP addresses. Outer client still verifies
the relay certificate; inner peers independently require dedicated CA
verification, exact server hostname and explicit certificate identity pins.

The HTTPS relay in the fixture terminates the outer TLS handshake and
forwards binary WebSocket data to an ordinary HTTP backend, rotating
between two local source IPs. The inner TLS stream is authenticated and
encrypted between client and backend only. No application bearer or body
is sent until the backend sends an encrypted challenge after verifying
client certificate identity. The fixture permits one request/response;
the challenge binds the request to that session, TLS protects records
and prevents ciphertext replay across sessions. Explicit frame, total
byte, frame count, message-size and session-deadline guards refuse
invalid protocols, malformed/oversize input and idle clients.

This is NOT a generic tunnel, and is not an implementation of any Vendor
operation. A future real handler would separately enforce the existing
bearer hash, owner/territory/service scope, operation schema, rate limits,
deduplication and uncertain-delivery behavior. No public remote shell,
arbitrary destinations or browser debugger.

**Release prerequisites:** independently authorized synthetic host-only
WebSocket echo/challenge proves Amvera's existing site and proxy preserve
binary frames and timing on the configured domain without any additional
resource or unexpected cost. No real secrets. Then implement a narrow
explicitly disabled-by-default route, application-level request/response
bounds and concurrency controls, certificate lifecycle/revocation and
independent security review. No silent fallback or trust of private ranges.
A successful local fixture is not proof of actual Amvera WebSocket behavior,
nor of autonomous Vendor collection. Existing routes/auth remain unchanged.
