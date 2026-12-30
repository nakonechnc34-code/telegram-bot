# Vendor/Maps alerts external process (OFF)

Separate from ordinary Vendor intake, Sales and scheduled ratings. Reuses
existing fresh collector proofs, row eligibility, durable seen/attempted,
receipt and no-retry semantics. No new sender, source, DDL startup or
production settings. Existing inline defaults preserved, external mode
requires explicitly provisioned dedicated database, witness login and
owner/mode/epoch control row. No public HTTP.

Control row is operator-only, fixed contract v1; review SQL is not a migration.
The existing dedicated-role attestation accepts only the new exact table
shape and narrow column updates for heartbeat. The shared session advisory
lock is distinct from ordinary Vendor intake. Every canonical claim and
finish transaction revalidates the live witness PID, 90-second deadline,
owner and exact durable mode/epoch, including after any intermediate commit
and immediately before provider call. Control-row share locks block mode
change during authorization and send; a dead process releases the session
lock. Unknown claims remain attempted and never retry. Deadline means
refusal, not permission to steal a still-held session lock. A lost session
during external I/O cannot turn an attempted send into another attempt.
A 90-second cycle losing fence before send leaves attempted, not a fabricated
receipt. Existing process may finish a provider call already begun;
operator must inspect in-flight claims before change/rollback.

Activation: install compatible code in all legacy copies first; verify
no old copies and all DB role/ACL/RLS and recipient proofs. Stop inline,
prove no live session / uncertain replay, provision durable row OFF,
separately approve mode external + fresh epoch and matching environment.
The independent entry `python -m scripts.review_alert_worker` needs existing
enabled flags, scoped Yandex DB, fixed witness role from vendor_worker,
exact owner and epoch. Do not copy web privileged DSN or expose HTTP.
If control or witness unavailable, refuse startup, no fallback inline.
Rollback: stop external, keep seen/attempted/receipt and source proof
history intact, switch row OFF; switch to inline with fresh epoch only
under separate authorization. Separate scheduled ratings still inline;
their distinct durable slot and exclusive cutover need own stage.

Synthetic tests use real PostgreSQL locks, separate processes and existing
mock review sender. No real Telegram/Yandex, VPS restart, credentials, actual
role provisioning or production cutover verified by this PR.
