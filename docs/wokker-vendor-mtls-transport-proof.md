# Vendor observation: independently authenticated TCP/TLS transport (design proof only)

## Reason
The existing HTTP ingress terminates TLS before the WOKKER application. Exact
private socket-peer pins keep current transport fail-closed but rotate with
ingress pods. Forwarded headers, private address ranges, and the bearer token
are not proof of the transport TLS boundary. Keep current HTTP trust checks
and every existing bearer/role/territory/deduplication gate unchanged.

Amvera's official [network documentation](https://docs.amvera.ru/applications/configuration/network.html)
documents both an HTTP(S) Envoy controller and an independent TCP controller.
It specifically allows a generic application to receive TCP by selecting
MONGO domain type (external port 27017), mapping run.servicePort, and routing
by SNI to a `*.tcp-<region>.amvera.tech` name. This is a documented transport
option, not a claim that arbitrary application mTLS is definitely supported:
actual end-to-end TLS pass-through has NOT yet been verified on Amvera. The
current public guide names the TCP zone as `amvera.tech`; no official TCP
`amvera.io` replacement or reachability confirmation was found. The account dashboard on
24 December displayed a notice that the technical amvera.tech domain was
blocked and that custom domains should use an amvera.io CNAME; this does not
establish a new TCP hostname or its availability. General inbound
network pricing (0/100/200 RUB per 30 days) does not explicitly settle TCP
pricing or simultaneous HTTP(S)+TCP on one project. Treat all three as
unconfirmed until the provider confirms them. Do not circumvent domain/network
restrictions or assume TCP is free.

## Candidate boundary
One separately approved, dedicated listener in the existing WOKKER project
could serve only the three observation operations if a real TCP/SNI synthetic
handshake passes. It must NOT expose the main web app or its routes.
Use an explicitly provisioned private server CA and exact TCP hostname/SNI,
verified by the collector, plus separate client certificate/private key and
explicit SHA-256 client certificate identity pin on the server. Keep existing
bearer and ACL checks as an independent required gate. No source credentials
or TLS private keys in the repository or logs; provision them via separately
authorized protected mechanisms. Deny invalid/revoked certificate, wrong host,
missing bearer, unexpected route, and all unknown transport situations.
Enforce bounded request and connection handling as on the existing endpoint.

The synthetic test uses generated temporary certificates and local raw TCP
relays only; it proves that network peer address is not needed for a genuine
end-to-end handshake. It also checks plaintext forwarded-header spoofing,
wrong CA, wrong hostname, wrong pinned client certificate, missing certificate,
and independent application authentication. It does NOT run the real observation
transport or access any external system.

## Before any live configuration
- Confirm from Amvera support or through an separately authorized synthetic
  TLS-only probe that the TCP service actually forwards opaque TLS with SNI,
  with no TLS termination/re-encryption. Host/client certificate verification
  and mTLS must both succeed end-to-end before any real payload is used.
- Keep existing port 8080 and domain route intact. Generic TCP docs describe
  mapping additional internal listener port (e.g. 28443) to service port 27017;
  confirm actual multi-port configuration using the platform's official
  validator, and confirm no unexpected cost. Do not apply configuration from
  this document. It is not a deployment instruction.
- Only if validated, implement the separate startup gate (OFF by default)
  and narrow listener for existing observation operations, with authenticated
  TLS identity AND original bearer/ACL. A collector client must explicitly
  choose the verified dedicated endpoint; never silently fall back.
- Keep the ordinary HTTP route unchanged and preserve rollback. If the
  provider terminates or blocks TLS, do not disable certificate checks or
  trust arbitrary private peers.

No Amvera configuration, existing app routes, production secrets, Vendor
access, or Telegram messages are changed by this PR.
