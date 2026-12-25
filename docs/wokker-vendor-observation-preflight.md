# Vendor: explicit protected receiver preflight

This is an additional operation of the existing authenticated order-observation
endpoint, not a new anonymous service:
```
POST https://wokkeruser.ru/api/internal/vendor-order-observation/preflight
Authorization: WokkerVendorObservation <existing separate credential>
Content-Type: application/json
{}
```
Use the interactive local client after separately authorized release:
```sh
python -m scripts.vendor_observation_preflight
```
The token is entered privately with getpass. No password, credential export,
secret in command arguments, provider browser, source request, snapshot,
guest data or Telegram call. Expected exact response is `{"state":"ready"}`.
The same existing config/source-allowed credential, owner, tested binding,
generation and mapping pins, active points and destination territory checks
remain; no queue table is read or changed. It intentionally does not require
`WOKKER_VENDOR_OBSERVATION_SEND=1`. No source/send flags should be changed solely
to obtain a successful preflight.

The fixed error categories distinguish the existing receiver TLS/Host guard
rejection (`preflight_tls_or_host_unverified`), credential/context rejection,
and disabled/unavailable config. An unrecognized response or network failure
is generic and stops. A successful preflight proves only the protected
receiver configuration at that instant; it is not evidence that the source
is authorized for automation, any new review exists, queue schema is healthy
or Telegram delivery succeeds.

## Verified proxy topology must be established separately

Amvera's official [network documentation](https://docs.amvera.ru/applications/configuration/network.html)
describes the external HTTP/HTTPS Envoy ingress and an intermediate access
service routing to an application replica. It does not specify a stable
literal socket peer address for this tenant, whether the forwarding header
is always overwritten, or what guarantees exclude other callers from that
peer. The external DNS address is not proof of the application's direct
socket peer. Do not infer the trusted peer from DNS, VPS IP, private subnet,
headers supplied by the collector, or an observed private peer without
independent tenant-topology authorization. Confirm the trusted peer and
header ownership from documented deployment topology or an authorized
provider response before configuring exact literal peer addresses. Until
then the receiver must reject the request. No TLS guard change, broad range,
proxy header substitution or certificate-validation exception is permitted.

## Source and unattended delivery boundaries

Two complete supervised reads and restart comparison prove the rendered UI
and local state, not permission for unattended source access, true feedback
identity, publication time or real delivery. Official Yandex [feedback integration documentation](https://yandex.ru/dev/eda-vendor/doc/ru/ref/Otzyvy/partner.feedback.post) describes a subscription-only feedback API with distinct feedback identity and creation time. The visible-page diagnostic does not establish entitlement to that API or permission for unattended browser polling. Confirm explicit provider authorization/entitlement for unattended access separately under the applicable account terms and permissions. If not confirmed, keep the
current one-shot, operator-supervised mode.

After this proof and separately approved receiver preflight, a later
supervised full snapshot may establish the durable server baseline (never
replay historical rows). Use only current-day new visible order observations
under unchanged exact territory, binding and mapping. The server returns a
single currently eligible candidate; the collector may verify its exact
rendered card/comment and dispatch through the existing bounded endpoint.
No fabricated feedback IDs or publication timestamps. Preserve empty/
ambiguous source states, stop on access challenge/expiry, incomplete scope,
unexpected layout, rate-limit, uncertain send or pin changes. No retries
after uncertain delivery; the server's committed attempt is authoritative.
The local diagnostic hashes/aggregate SQLite state does not arm server
delivery. Only after a real authorized end-to-end live receipt plus restart
without duplicates may a separately reviewed unattended worker be enabled.
