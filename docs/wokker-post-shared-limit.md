# Shared POST limit (OFF candidate)

**Guarded installation:** старые raw DDL файлы являются каноническими определениями, но не самостоятельной безопасной установкой. Сначала пройти [общую защищённую fresh-install репетицию четырёх таблиц](wokker-shared-quota-install.md) с фактическими ролями обоих пулов и явным согласованием. Не выполнять raw DDL по отдельности.

This removes one overlap gate without enabling overlap: the existing per-IP,
cross-route POST window is kept (configured API_RATE_LIMIT_PER_MINUTE, 60s),
but can be reserved atomically on PostgreSQL. All methods except POST keep
existing behavior; existing trusted-proxy IP parsing is unchanged. No raw IP
stored in the new tables. Legacy flag absent/0 preserves original local quota.

`WOKKER_POST_SHARED_LIMIT=1` is a *separate* mode from shared login. It needs a
stable independent random 32-byte HMAC key (environment
`WOKKER_POST_LIMIT_HMAC_KEY`, exactly 64 hex), config row with HMAC-SHA256(key,
bytes `wokker-post-key-v1`) and exact configured quota. Never print or store the
key in PR/logs. Same DB clock, row lock, domain-separated IP bucket. Replicas
using another quota/key or missing schema cannot admit POST. No reset/refund;
bounded opportunistic removal of buckets older than two minutes. 503 with
no-store on failure before dispatch; no silent local fallback.

**No exposure/permissions change in this PR.** [SQL](sql/wokker-post-shared-limit.sql)
creates empty FORCE-RLS tables and revokes PUBLIC. Before actual commissioning,
identify the exact runtime role and schema owner; seed immutable config as
approved operator; narrowly grant SELECT on config and SELECT/INSERT/UPDATE/
DELETE on attempts plus matching RLS policies only to that verified runtime.
Do not invent a role name or grant anon/authenticated/service-role access. In
particular, a login role with BYPASSRLS is not proof of ACL isolation. Rehearse
operator/role/rollback on restored DB, then independently verify real role,
RLS, key binding, query lock/statement time and DB pool capacity. Do not copy
production data for this PR. Explicitly approve any runtime activation.

Preserve singleton and both sender modes. Do not activate now: legacy local
quota cannot be imported, requires a verified POST-free full 60-second window;
all replicas must be identically configured before traffic. If mode is unavailable,
do not automatically revert to local quota. Rollback requires the same drained
singleton/window and approval; never delete active counters. This is not a
permission to enable overlap. The first-login/challenge shared-login code is separate from this quota; both
shared modes require real provisioning/verification. Shared iiko network
reservation, worker/provider/DB/migration compatibility, graceful old/new process
drain and actual ingress behavior remain independent gates.

Pillow audit remains independently open: the maintainer's
[GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)
lists affected <=13.0.0 and no released patched version as of 27 December.
Do not downgrade or suppress the dependency audit. Existing image controls remain unchanged.
