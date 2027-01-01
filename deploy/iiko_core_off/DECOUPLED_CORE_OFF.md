# Decoupled central iiko core and private snapshot service (OFF)

The provider authority must not depend on a portal, Sales, Control, Orders or
Admin container ID, their UI code hashes or their presence. The existing active
persistent runtime is **not modified or activated** by this package.

## Components and trust boundary

1. **Collector**: exactly one UID10011 provider reader, network none, dedicated
   private PostgreSQL admission ledger, pinned iiko credentials only from its
   protected mount, same logical account/revision/fingerprint and quota. It
   schedules iiko reads independently and commits immutable qualified source
   generations; no user or sibling request triggers a live iiko fetch.
2. **Per-request provider broker**: root process checks the dedicated collector
   and ledger exact protected profile, the root-owned protected credentials/
   relay/ledger mounts and volumes, and negative isolation invariants of any
   sibling. A safe sibling may appear/disappear/update without changing the
   provider-perimeter digest. No global Docker ID allowlist or web hash controls
   core availability. A foreign container with protected mount overlap, unsafe
   capabilities, host/egress network, collector UID, or unverified internal
   network causes provider HOLD. Existing user-approved standing authority and
   actual durable claim are still mandatory. Fresh root check before each
   stream, one-use signed short-lived ticket, no retry/replay.
3. **Snapshot service**: exact existing qualified immutable V2 reader, separate
   UID10010/GID11010, supplemental reader group11008 (Admin UID10009/GID11009 remains separate), read-only source mount, no provider credentials/ledger/
   SQL/network, root:11010 mode0440 policy and per-module service UID/GID allowlist and restaurant/
   date/metric scope. Unix socket is the safer same-host equivalent to a
   private internal IP; if modules move to another server, introduce separately
   reviewed private mTLS without public listener. Read-only requests never
   cause a provider action. Pointer is rechecked before responding.
4. **Modules**: Portal owns native session authentication and routing only.
   Sales owns its original UI and its own read-only service. Control, Orders,
   Admin and other siblings have independent containers and their own scoped
   app DB roles/APIs. They use the internal snapshot service only for required
   data. No module sees provider credentials, ledger or direct external iiko
   transport. End-user/restaurant permissions remain enforced by the module;
   service allowlist additionally bounds its maximum scope.

## Snapshot contract

Request (one line JSON): version 1, operation READ_SNAPSHOT, request ID, exact
restaurant_keys, ISO dates, metrics, explicit allow_stale. Peer identity comes
from Linux SO_PEERCRED, never from request parameters. Maximum response and
request sizes, per-module key/date/cell quotas and metrics are bounded.
Response is per restaurant/day/metric with coverage, generation, observed_at,
status and only the permitted metric fields. FRESH/ARCHIVED/STALE/
STALE_LAST_KNOWN/UNAVAILABLE explicitly distinguished, latest unknown coverage
remains visible even when caller separately asks for last-known values.
Never zero-fill unavailable data, never coalesce stale data silently, never
infer channels, never blend independent metric generations as one qualified
aggregate. Pointer CAS race returns unavailable after at most one local retry.
Historical restored data before the core archive cutoff remains a separate
legacy source, not invented by this API.

## Required actual root integration (not implemented here)

The two source contracts and executable Unix API are tested offline. Before
any actual activation, root must stage exact adapter/source files and signed
owner service scopes, bind immutable source RO, create dedicated runtime
identity/socket ACL and no-network read-only service, after independently verifying those UID/GID are unused. Existing Sales worker may
remain on its exact RO pointer during migration; migrate one consumer at a time
and compare output. No public socket, no HBA/role changes by this package.

Provider perimeter needs a root adapter that canonicalizes actual mount paths
and local volume devices, verifies the internal network's firewall deny rule
and central protected identity, and obtains exact actual GateCore claim before
each stream. Ticket MAC key is unrelated to iiko secrets, root-minted and only
permitted broker/relay; root broker durably consumes nonce before opening TLS.
The pure ticket/perimeter contract does not implement that broker or firewall.
Module updates need no collector pause when their isolation remains valid;
a truly unsafe/unverified boundary is HOLD until safe, without replay or
forcing an unrelated UI release to stop the collector. Keep current runtime
unchanged until next separately approved planned upgrade and real evidence.
