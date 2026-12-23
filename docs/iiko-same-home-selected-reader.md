# Verified same-home additions: selected mobile attendance reader

Separate from the desktop review/write flow (#544). This is an opt-in reader for the existing mobile web schedule. It does not import personnel, change the original server map, reassign employees and shifts, or relax access. An operator must separately approve and provision the protected storage. No database or Amvera changes are performed by this branch.

## When an approval takes effect

Only the actual superadmin pilot gets additional attendance. A current point, current unexpired base and generation, non-reused personnel number, active same-home employee and unique approval must still agree. Employment changes, revocation of the viewing session and replacement of the base invalidate eligibility. A missing, conflicting or unavailable proof is **not** absence. Similar names and another organisation are never matched. Effective from the Moscow approval date; not proof for earlier days.

`WOKKER_IIKO_ROSTER_LINK_READ_ENABLED=1` is separate and OFF by default. Also requires the existing guarded day refresh, shared snapshot, review write switch, provider budget and account hold. Enable only after configuring the protected review schema and base generation. Restore flag to 0 to immediately resume the existing static-only scope. Not a source type or an access-role switch.

- Selected day and first-screen exact cache keys incorporate the full effective roster, final eligible IDs and approval evidence revision. A prior static zero is not reused as a result for a larger roster. Repeat opens reuse confirmed exact data; a stale zero is never shown. The provider operation is batched for that point and uses ordinary token reuse/refresh and the same quota/account hold. Background warming remains static-only. No second parallel request is made simply to fill additions.
- The separate selected-row diagnostic evaluates the same approved set. The 15-point cache-only report explicitly labels its results as **base map only**; no new query per restaurant.
- A legacy historical request at a point/date with a verified effective addition (or unmeasurable scope) gets its existing plan and a clear statement that this history has not been measured. Normal historical views for points/dates without an effective addition and existing alias access remain unchanged. No backfill or fabricated counts. This first iteration does not repair yesterday's missing card retrospectively.
- No new start/finish provenance is invented; rows that the attendance source does not return cannot be manufactured. Do not equate no source row with absence or with payroll hours.

Test a synthetic review consent, current-day mobile refresh, cached reopening, and subsequent changes of home, personnel number, employment status and session. No real employees, API calls or external secrets are necessary. Enablement, live coverage and any rollout require separate verification/approval.
