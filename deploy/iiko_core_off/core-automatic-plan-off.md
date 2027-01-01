# Automatic CORE grouped phase planner OFF

Exact #1050 (actual prior16, 14 active cards, 22 present + 6 UNKNOWN)
and #1056 (old independent hourly + payment receipt checks) are the
basis. This draft is not a running collector. No network/client/secrets,
start, production DB mutation, release or Sales publication. It prepares
one durable private phase plan for future separately qualified host.

- Reuses old `utils/iiko_sales_worker.py` 65f2def L28–43 target fast-network
  180s per restaurant (one chosen point 60s in old mode only), and actual
  old 2-date report semantics. A target schedule is not an API rate.
- One cold phase is four allowed requests (AUTH/TREE/META/grouped OLAP)
  for all currently independently approved active cards together, not
  four per restaurant. Existing exact 2/600/60/1000 gate and all four
  recorded bucket/account cooldowns remain authoritative.
- Revenue → independently admitted hourly checks/discount → independently
  admitted payment checks. The historic `core_network_receipt_metrics`
  attaches only verified parity; no summing payment receipt counts into
  unique receipts. Six absent cells remain unknown, not zero. Current-day
  revenue may change during 600s gaps, so unmatched data is not published.
- The next phase waits for max(account, every required bucket, due) and
  fresh scope authority through its 90-second bounded run. An expired
  scope or date rollover holds for reviewed refresh. This is intentionally
  conservative; no speculative quota or production load test.
- The current exact shared guard registry binds token to scope for 300s
  (pinned original `utils/iiko_shared_admission.py` L97–109). Official JWT
  lifetime is 1h, but cannot bypass that shorter existing guard across
  600s phases. Cold requests remain valid; later separately reviewed
  persistent host may cache in-memory token by account/revision and
  verified expiry, with singleflight and no persistent token or logs.
- The official group request caps are unpublished; old 180/60s is a
  cadence. See [iiko rate limits](https://api.iiko.help/docs/en/concepts/rate-limits/)
  and [authorization](https://api.iiko.help/docs/en/concepts/authorization/).
  No quota probing. Existing 429/Retry-After state is retained; one new
  independently scheduled known 5xx/429 retry generation at most, no
  direct retry on transport uncertainty, 400/401/403 or unknown mismatch.
  No indefinite deadline reset. No current policy reduction.
- Read-only inspect SQL verifies exact isolated dedicated DB identity,
  16+ historical attempt hashes, same account/revision and fresh clock;
  request UUIDs are private, no business rows/credentials. The planner
  derives deterministic request UUIDs, checks exact old history on every
  phase, and requires complete prefix and same account on result. The
  future boundary must actually use these request UUIDs in GateCore; do
  not use raw HTTP or the prior random one-shot request factory.
- Append-only protected journal lock prevents concurrent local planners
  and replay of unresolved intent; never erase on crash. Existing
  GateCore advisory lock/lease and durable admission remain mandatory.
  A completed private phase is not a publisher receipt.
- `historical_baseline` adapts digest-pinned #1050 private candidate;
  separate trusted root host must verify its complete index/ancestor,
  current scope and existing held16 snapshot before calling. The script
  starts no worker and refuses automatic_approved=true.

Actual next steps: standalone host integration with explicit persistent
owner policy, fresh independent scope/runtime identity and local direct
gate; exact durable phase claim/reconcile and isolated TLS; then separate
real one-shot hourly/payment qualification and complete publication
admission. Until those gates are met, no live publication and no 600s
change. Target CI uses disposable PG17.12 Unix socket and exact old
Sales parser fixtures; no real environment or provider.
