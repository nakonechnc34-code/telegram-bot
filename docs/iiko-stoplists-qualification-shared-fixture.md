# Stop-list one-pass qualification: current blocker and shared-admission fixture

No real API requests, credentials, production DB/migrations, changes to Sales,
or app registration in this draft; new gate is disabled by default.

## Verified actual code gap

At #819 0a123c7f, `utils/iiko_sales.py` invokes
`scripts/check_iiko_sales_access.py:iiko_request` directly for access token,
inventory tree and OLAP. The credential form is `/api/v2/access_token` with
appId/clientSecret/apiKey, not proof this token permits stop-list methods.
`CHECKS` includes /api/1/organizations but no terminal_groups, is_alive,
or stop_lists. The optional WOKKER_IIKO_ACCOUNT_HOLD_ENABLED block only
checks shared 429 feedback before opener.open. It provides *no regular
request admission* or single-token-owner guarantee; each Sales flow obtains
its own token. `utils/iiko_roster_sync_budget.py` is separate scoped budget
logic, not evidence that these ordinary Sales requests participate.
Therefore do not extend the allowlist or run parallel read-only preflight
against the existing account until all live consumers are proven coordinated.

## Enforceable disposable shared gate

The PostgreSQL fixture uses one account row lock for both lanes before bucket
locks, fixed exact known read paths, explicit account/revision ownership,
per-method and global cooldown and one owner/request fence. Every accepted
attempt is durable before transport; a reused attempt cannot be claimed.
Unknown or expired owner is not deemed finished by the passage of time:
the account remains blocked. Only matching unexpired known-quiescent
completion releases it. Exact late 429 may record a shared hold once but
cannot release any owner; minimum 60 seconds, indefinite hold for long
Retry-After, no shortening. Unknown account/revision, unapproved owner,
non-boolean gate, unsupported method, ledger overflow and clock regression
block. The existing fixture host/DB/role restrictions remain and separate
WOKKER_IIKO_SHARED_ADMISSION_FIXTURE must be enabled.

Synthetic intervals are not provider quota, and priority/fairness,
multi-process provider quiescence and real throughput remain unproven.
No real transport is provided. Production would require centrally routing
*all* normal Sales/attendance/other calls sharing the key through one
owner, establishing account aliases and method quotas/ownership, separate
migration/ACL review, and verifying impact on Sales before any activation.

## Next real one-pass preflight (not yet implemented or authorized)

Only after the central ownership and normal admission gate exist and are
verified, add an admin-only bounded operation using that approved broker:
resolve exact restaurant IDs and configured groups via the verified existing
registry, acquire its one account permit for each of the four existing
adapter methods, and report only counts of requested/mapped/online,
complete/held/error and fixed reason codes. No credentials in outputs;
no second token acquisition from stoplists, no provider mutation, webhook
change, Telegram, or database write of stop-list data. Compare group-level
completeness independently; HTTP 200 is not freshness proof. Missing
permissions should be a single scoped error, not repeated calls per point.
Use existing source adapter and do not call iiko via uncoordinated CLI.

Once technical ownership is verified, user needs only one route/group/topic
selection and approval of the ordinary test send; no per-cash-register
configuration. Current gate is not proof of actual live ownership.

## Verification

Disposable PostgreSQL workflow tests: competing Sales/stoplist claims via
independent connections, shared dictionary/global cooldown, early and late
429, exact owner mismatch, replay, expiry/unknown hold, default OFF and
unsupported paths. Existing #819 atomic publication and mock-dispatch
tests run alongside. No real provider requests.
