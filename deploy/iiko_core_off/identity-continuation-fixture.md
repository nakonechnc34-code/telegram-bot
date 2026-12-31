# Future identity continuation, and one-time credential provisioning — OFF

**Test-only; no operator command and no live grant/credential/provider access.**
The existing identity-only #983 and one-shot #985 remain unchanged and refuse a
nonempty ledger. Never clear a hold, reset/truncate/replace this ledger, create a
new account, or replay the previous AUTH reservation.

## Independent continuation review (not executable here)

The prior read-only diagnostic must be externally pinned, same exact
independently reviewed diagnostic JSON: one AUTH complete, no limited feedback,
one active unheld account, no owner/request/lease, four method buckets.
That sanitized report is not enough to prove the exact immutable prior row.
An independently authorized **read-only** verifier on the actual dedicated
ledger must additionally pin the canonical PostgreSQL digest of the one full
prior attempt row and of the complete initial account/method/attempt state,
hashes calculated inside PG, not publishing UUID/HMAC/rows. Independently
check exact dedicated cluster, role and original grant identity (account,
revision, HMAC binding/fingerprint), known caller fence, source and residual
unknown quota. No production/source business DB reads.

A separately reviewed private continuation envelope binds:
- freshly reviewed base #983 identity arm **with the same existing** account,
  revision, credential and company fingerprints, original binding, original
  dedicated gate, exact point mapping and 2/600/60/1000 local limits. Existing
  random-ID/new-grant materializer is inappropriate for this continuation.
- exact sanitized previous diagnostic digest, exact private prior row digest,
  exact initial whole-ledger digest, same grant identity/fingerprints, external
  prior evidence digest, previous AUTH complete/no rate limit, immutable grant
  and no reset.
- separately approved new two-call single-point consent, explicit prior/base/
  diagnostic digest references, no retry/reset, residual-capacity acceptance
  and trusted native owner input/authorized secret use. Actual old/doc/owner
  review timestamps, original short TTL, no fabricated refresh.

The fixture uses the same original gate, advisory batch lock, credential HMAC,
two-second account pacing and 600-second bucket cooldown. The prior row hash
is rechecked before every gate transaction and before publication; on mutable
transactions it is row-locked. Preflight requires its exact full initial
ledger digest, exactly one old AUTH-complete attempt, no owner or hold, and
all original account/bucket cooldowns elapsed. New permit IDs only, two new
requests maximum, no reuse of prior request/token. Final verification requires
the identical old AUTH row plus new AUTH complete and TREE complete, no
limited feedback, no owner/hold. Private result only records the identity
and final ledger digest; no report, financial rows, publication or scheduler.
If a probe fails, keep every attempt, no retry. #990 allowlisted phase codes
differentiate known HTTP status / token rejection / gate failure etc, never
log response bodies, credentials, token or correlation IDs.

The callable fixture refuses non-fixture account/revision, requires explicit
synthetic flag and only loopback network interfaces, and hard-binds the
original TLS connection to an ephemeral local synthetic server. There is no
production mode or actual network route. Separate real runner, independent
proof and owner consent would still be needed.

## Optional separately approved persistent credential vault

The prior owner TTY entry and in-process token were intentionally not retained.
They cannot be recovered; do not ask for password in chat, reveal old masked
Amvera values to an agent, scrape a screenshot, or keep it in env/
arguments, GitHub, Docker image or debug logs. If the owner elects to avoid
future manual input, one-time direct trusted native hidden provisioning of
the existing three authorized app credentials is a distinct action requiring
explicit approval. Owner scope, actual provider permission and secure
handling still matter; prior HMAC verifies equality, not provider validity.

Proposed on the existing encrypted LUKS2 vault (no new paid storage):
- root operator verifies actual pinned LUKS2 mount, no swap/core dumps, separate
  service-only directory, canonical paths, exact owner/permissions, no other
  host/service access, and a fresh independent stored fingerprint/binding
  reference. Root owns directory, collector GID10011 only traverse/read,
  mode0750; bind **only** the credential file/limited directory read-only into
  that one hardened worker, never the vault or business database.
- One physical owner native TTY hidden prompt for appId/clientSecret/apiKey.
  Verify both existing bundle HMAC and company-key HMAC against independently
  pinned receipt before any file creation. Failure: no file, no provider.
- Canonical JSON file is created as an exclusive temporary root0600 file inside a root0700 staging subdirectory on the
  same protected filesystem (collector cannot traverse intermediate contents), fsynced, owner UID/GID10011 mode0400, published
  atomically without replacing an existing target/symlink, directory fsynced.
  Read only into verified process memory; no token persistence. No auto-rotation
  or hidden extra credentials. Separate approved rotation/revocation.
- LUKS2 gives protection at rest; a privileged root/compromised online host
  can still access the mounted volume. Use independent encrypted backup policy
  as appropriate; never include credential material in general app archives.
  No claim of TPM/external secret manager on this VPS without proof.

Synthetic-only credential fixture demonstrates one native **hidden** entry of
fixture values, both HMAC predicates, owner UID0400, ordinary UID denied,
exclusive atomic publication and existing-file/symlink rejection in disposable
tmpfs. It refuses every non-fixture value and non-fixture path. It does NOT
install a real secret or prove a physical LUKS2 provisioning operation. Actual
secret-store implementation and owner handoff require separate reviewed
approval, no live use from this draft.
