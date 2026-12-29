# Attendance source retirement — plan-only compatibility

The production web roster and native V7 now read only published shifts and
the authorized restaurant directory. The old attendance-day, check shift
mapping, cache coverage and refresh operations no longer provide data (404
for stale clients). Even stale iiko feature flags cannot trigger a provider,
map or cache operation through these routes. Native clients keep their stable
plan-only response shape: measured attendance is unknown, not zero. The
existing V7 previous-date published plan view remains available under its
normal scope; the old legacy attendance-history action is unavailable.

No change to the original schedule editing/publication, manual timesheet,
payroll, Sales, stoplist credential reuse, or any database/migration file.
Retained historical source rows are verified byte-for-byte unchanged in
isolated PostgreSQL; old modules remain pending dependency retirement.
No source, data deletion, configuration, migration, production or Telegram
operation is part of this candidate.
