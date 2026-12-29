# Private staging checking alignment (OFF)

Separate receiver-only policy: WOKKER_VENDOR_PERIODIC_CHECKING_ALIGN=1,
only with existing FAST_PULL, ORDER_ALERTS, ORDER_SOURCE_OK, PARTIAL_PROOF,
valid unchanged standing grant/route and normal authorization. The private
mTLS client distinguishes only the exact existing listener HTTP409 frame
(application/json, body {}, valid bounded framing); other HTTP/transport
failures retain the normal refusal and 300-second backoff.

A conflict before a new durable claim, or during an exact drained transport
ACK after locked DB clear, may cause one authenticated health-only GET on the
same pinned peer, with authorization rechecked before and after. Only the
explicit validated checking/checking state enters existing source_checking
cadence (next health poll after 30 seconds; while still checking no snapshot
or proof read). Healthy/stopped/stale/malformed/unavailable/mismatched
authority cannot qualify. The original conflict request is not retried.
A post-durable-claim proof conflict remains the original failure and never
accelerates or reclaims an uncertain delivery. Normal provider polling,
source proof age, claim margin, receipt/ACK, immutable route, no-repeat
and owner quarantine/terminal-unknown gates remain unchanged.

The independent fixed-phase diagnostic captures the child-task exception
before crossing its context and logs only a bounded SQLSTATE allowlist.
No raw response, query, data, route, IDs, exception text or secrets.
No source listener change required. Default OFF; no startup DDL.
