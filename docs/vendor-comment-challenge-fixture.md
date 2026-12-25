# Synthetic comment challenge — laboratory contract only

The tests in `tests/test_vendor_comment_challenge_fixture.py` implement a single
in-memory challenge/response slot with fixture-only identities. The production
application does not import it, no endpoint exists, and no new service or flag
is enabled. This is intentionally not an unattended Vendor implementation.

The synthetic contract binds a short-lived (120 seconds, fixed) request to the
exact server decision, complete snapshot digest, authorization scope digest and
single restaurant/order/rating/day candidate. Request and response signatures
are domain-separated; the response echoes the challenge identity. Unknown,
incomplete, changed, expired, malformed, tampered or replayed evidence fails.
Explicit observed absence and observed non-empty sanitized text are distinct.
Every receive attempt invalidates the slot, even if verification fails. New
fixture instances reject old receipts; no provider send or durable mutation is
implemented here.

A production protocol would require independent scoped ownership verification
and an approved source model; a real browser adapter must derive the snapshot
digest from the complete visible page, not trust a submitted digest. It must
re-check the entire prior snapshot and exact candidate, read only its rendered
comment and prove absence by visible layout. A pinned mutually authenticated
channel, a server-issued challenge, ephemeral keys and durable one-use state
would need separate verification. The existing PostgreSQL claim-before-send
and uncertain-no-retry path remains mandatory; no production attestation or
automatic sending should be inferred from this fixture.
