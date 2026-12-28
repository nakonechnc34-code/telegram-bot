# Selected current-day claim: isolated V1 transaction rehearsal

No production route, provider integration, new schema migration or feature
activation. The existing sender default path remains oldest-first. The isolated
lab imports a private selection seam, validates the configured owner session
and existing current receipt, exact fresh proof, lease/epoch, mapping and route,
binds a maximum 30-second consent to this specific selection, and inserts a
durable one-time decision record in the SAME transaction as the existing V1
unique claim (deferred FK). The fixture only accepts yandex_collector_test
database and collector_ci user. Preview aborts and rolls back any preparation;
invalid consent writes nothing. The actual sender claim and subsequent
authorization remain shared and refuse uncertain/delivered identities.
A separate connection verifies that while the confirmed item remains
attempted neither automatic nor repeated manual claim can progress.
A separate concurrent race case previews the automatic head and releases two real PostgreSQL connections together; only one claim succeeds, and an injected SQL CHECK failure in consent rolls back the whole claim. After the actual sender validates a synthetic provider result, the other
eligible item still progresses normally. The production dashboard remains
read-only: there is no endpoint or way to supply the callback from a request.

Missing: actual production owner-selected HTTP/UI, verified source/session
binding before/after claim, independent current-publication semantics, real
receipt/role/ACL/backup preflight, migration, crash/restart drills, prior-day
proof, and authorized provider handoff. No delivery is implied by preview
or committed attempt. Do not mount the lab in production.
