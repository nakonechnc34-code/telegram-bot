# Local provider ticket broker (OFF)

Separate root-local Unix broker, no direct provider network. A future relay
requests a ticket for its exact already-claimed request UUID, method and ordinal.
Root checks actual running Docker peers for **negative protected-boundary
invariants**, not web IDs or arbitrary UI file hashes. It verifies exact
central collector/ledger security profiles, canonical bind/volume paths, no
privilege escalation, ledger socket identity and read-only native PG claim with
correct account/revision/fingerprint/database/system identity. Safe modules
may join/leave/restart without changing provider authority. Initial executable
adapter supports network-none siblings only; private internal IP requires an
independent verified firewall reader. No unsupported network is treated as safe.

Tickets use a root-issued distinct 32-byte HMAC key (not iiko keys), maximum
four seconds, exact existing durable claim, O_EXCL/fsync issue journal, and
separate relay O_EXCL/fsync consumption marker before TLS. Duplicate request
or nonce, expired ticket, wrong claim or boundary violation is HOLD; no
automatic retry. Existing strict 600-second bucket and standing provider
authority unchanged.

Actual root source stage and configuration review, exact central profiles from
the new live collector/ledger, protected key and journal, relay UID/GID/socket
approval, and integration into the existing relay before outbound TLS are
still required. The executable adapter is source tested with fake Docker/PG,
not a real claim. Root is trusted to prevent a privileged Docker/host mutation
between a fresh perimeter check and the short-lived permit. Current live
collector and UI unchanged. Do not start this service as an unreviewed parallel
provider client; it has no provider transport itself.
