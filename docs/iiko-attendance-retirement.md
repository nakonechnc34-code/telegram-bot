# Retire old iiko attendance integration — step 1

Production no longer needs the attendance collector. Keep all existing
attendance and roster-derived historical tables, mappings, schedule publication,
manual payroll/timekeeping data, migration files and audit records. No DROP,
DELETE or data migration is part of this source-only stage.

Disable WOKKER_IIKO_ROSTER_WARMUP_ENABLED, WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED,
WOKKER_IIKO_ROSTER_ATTENDANCE_ENABLED and WOKKER_IIKO_ROSTER_REFRESH_DAY_ENABLED
in the operational configuration (separate authorized action). The compact
legacy web schedule was verified in actual isolated PG with these flags OFF
and shared settings retained. Startup no longer mounts the collector, so a
stale warmup flag cannot start automatic collection or prune old facts.

The old desktop attendance-personnel identity review, same-point workflow,
navigation and browser assets are removed from the production app. The old
server-side standalone modules and historical tests remain temporarily for
dependency review, not mounted. The old web/native on-demand attendance
compatibility paths still fail closed with the four OFF flags and will be
retired in the next isolated step. Ordinary schedule/manual attendance and
Sales remain untouched.

Do not remove or rotate the existing roster APP_ID/CLIENT_SECRET/API_KEY,
shared admission configuration or roles; stoplist credential reuse/diagnostics
explicitly uses these credentials. No provider, production DB, environment,
or Telegram changes were made by this code candidate.
