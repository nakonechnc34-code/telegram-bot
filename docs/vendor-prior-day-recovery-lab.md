# Prior-day Vendor recovery: synthetic contract lab, not deployable

No runtime feature is added. There is no flag or endpoint to turn on, no new
database relations, no provider read, no Telegram message and no activation.

Existing source can legitimately observe a complete actual two-day rolling
window. The ordinary partial witness ledger intentionally clears when the
Moscow day changes; its comment parser accepts only actual current-day cards.
The current cutover recovery wire/receiver require same-day feed and pending
rows and refuse durable deferred rows. These guards must stay unchanged.
A stored prior-day "visible" or "absent" proof is NOT a fresh source proof
today. The latter means no guest comment on a visible card, not a missing card.

## Next implementation candidate (separate OFF mode, not this PR)

* An owner-authorized short exact manifest (at most 30 min, no date rollover)
  targets only still-pending prior-day deferred records from the existing
  immutable origin receipts. Current separately authorized provider grant,
  owner, pins, epoch, route and exact row/hash identities are required.
  Never infer publication date from order number. Only previous displayed
  Moscow day, not older history.
* A fresh exact full two-day source capture before and after the targeted
  card read, observed within the authorized window and normal 10-minute
  TTL; identical canonical normalized sets, points, count, filters, coverage,
  date window. Browser checks origin/auth/blockers/filter/total and the exact
  unique rendered prior-day card (label "Вчера", point/order/rating) both
  before and after explicit bounded comment read; verify sanitized text or
  explicitly verified no-comment. Missing review, rating/point change,
  uncertain layout or comment change is not no-comment and cannot authorize
  an attempt. Do not retry access errors or reuse old text or proof.
* Distinct prior-day immutable receipt binds original deferred hash+receipt,
  current source digest and after-capture digest, exact manifest, route,
  grant expiry and proof digest. Existing current-day recovery receipts
  cannot encode these facts or accept old deferred scope without weakening
  their guard. Whether to add an isolated receipt relation or extend the
  existing claim model must be settled with audited PG17 migration, actual
  runtime role/ACL and concurrency before writing production SQL.
* Use existing common locks and pending-only compare-and-set, inspect both
  claim ledgers plus immutable HOLD under the lock, and require no existing
  receipt/claim/attempt/unconfirmed evidence. Never reproduce or repeat an
  attempted provider call, including an unknown delivery. Preserve immutable
  history and exact route. Do not suppress missing, mismatched or unverified.
  No current queue/global feed advance or ACK in this independent recovery.
* Validate separate authenticated, pinned TLS wire; actual source/browser
  proof for authorized prior-day rows; DB rollback/ACL/RLS/owner and
  two-worker normal+recovery races; exact immutable claim/delivery unknown
  response; production OFF verification; explicit bounded approval before
  initial send. No automatic retry.

The synthetic test oracle covers complete two-day source scope through the
unchanged production read-only validator, exact card/day/comment status and
illustrative authorization/pending/no-claim fences. Its booleans are synthetic
inputs, not proof of actual authority, route, claim absence, transport, DOM
or transaction safety. It is not imported by runtime and does not implement
or qualify any send, recovery or release. No raw real review data is used.
