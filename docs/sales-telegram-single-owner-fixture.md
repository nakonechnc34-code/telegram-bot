# Sales Telegram scheduler: single owner handover, test-only design

No runtime code, worker mode flag, migration or production configuration
is changed. This candidate runs the actual existing schedule.tick and
actual 048 durable claims in disposable PostgreSQL16/17, with synthetic
settings and mocks for **every** provider operation, report and send.
No Telegram token, destination, real data or external request. The
test-only wrapper uses separate DB sessions (same behavior as independent
process lock ownership), not actual production worker service or process
supervision. It is not a deployment mechanism.

At exact main65f2deff app.py:1008–1010 unconditionally starts Control
schedule, email and Sales Telegram schedule. Do not copy app.py into more
containers, or turn off all jobs in Core without their verified replacement.
Sales Telegram schedule (utils/sales_telegram_schedule.py worker/tick)
is the first limited extraction candidate: it already claims durable
unique chat/topic/slot and territory/slot before send; same slot attempted,
sent, unconfirmed or skipped is consumed. Unknown must never be treated
as success or retried. Revalidation of schedule revision under lock remains.

Proposed future protocol, requiring separate runtime implementation and
approval: default inline exactly preserves old behavior; OFF external
feature with independently configured owner/epoch and reviewed DB singleton.
Both upgraded Core and standalone use same session advisory lock before
ANY cycle/preflight/provider call, and verify exact owner/mode/epoch,
live backend lock witness and actual role at all critical boundaries.
Operator obtains the same lock for handover and confirms prior owner
quiescent. No mixed old unpatched Core or two restored writable databases.
No auto activation from an environment flag alone; malformed/unmatched
state refuses work. Keep role minimal, dedicated token/DB TLS and bounded
pool; no app.py startup, HTTP login, migrations or other workers.
Preserve existing durable claims, exact due slot/latest-day and destination
verification; manual settings/test-send remain original Core under existing
permissions. Do not override provider limits or replay old history.

Actual tick may perform blocking network calls via asyncio.to_thread.
Cancelling its awaiting coroutine does NOT cancel the thread. A graceful
worker stop must cease admission, drain bounded in-flight cycle, retain
ownership until its provider thread and claim finalization complete.
If forced kill/DB or network uncertainty occurs after durable claim,
never send the same slot again; keep attempted/unconfirmed for manual
reconciliation. Cannot guarantee a provider response after timeout.
Fixture proves shielded graceful drain while a synthetic send thread is
blocked, actual claim persistence and one-owner exclusion while preflight
runs; separate test loses lease connection before claim and old cycle
cannot enter next DB action. Production needs explicit fences immediately
before provider preflight, claim, revalidate/send and finalization, not
merely the fixture's pool-acquisition wrapper. Verify actual DB role ACL,
credential scope, lock-loss/handoff/process kill, timeout and durable
receipt, schedule update races, one-owner registry and restart health on
the actual release before enabling. No no-downtime claim yet.

Core HTTP-only, periodic Control schedule, email, Sales iiko, Vendor,
iOS/FCM and other cleanup contexts are separate boundaries. Existing
reviewed Vendor worker lane is not altered. Shared DB and same original
WOKKER portal stay; no public module login, no extra paid hosting.
