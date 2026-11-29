# CONTROL 3.2 release gate — 2026-11-29

Evidence for 6fcb3900ca368a71ae7c471b3a07f6aa07fbbad7:
- All five workflows successful (quality 46272079446; browser 46272079712; attendance PostgreSQL 46272079482; attendance Compose 46272079729; sales PostgreSQL 46272079445).
- 730 Python tests passed, 34 skipped, 1 warning; 113 Chromium tests passed. Dependency audit found no known vulnerabilities.
- Actual application startup migrations applied twice; session revocation, guest privacy, scoped audit/correction lifecycle, analytics, historical identity redaction, combined test database backup/restore passed.
- Browser artifact 15315005177 contains current synthetic-fixture review screenshots, not production data.
- Integrate main c2ac2669e635efd12565c3727d551d391a1978bc (two newer commits affecting admin docs, JS, CSS and browser tests). Tree comparison finds no overlapping modifications. Repeat all checks on the integration commit.

## Open release gates
1. Latest integration commit CI. Do not equate previous green runs with current approval.
2. Final visual review of all screens against the approved 3.2 reference; exact visual parity not established.
3. Physical iOS/Android installation, camera, offline reconnect and print/PDF. No durable offline draft storage; pending edits can be lost on forced close before sync.
4. Production backup/restore readiness and deployment impact confirmation. CI backup uses synthetic DB, not production. Main has automatic deployment; merging may trigger it.
5. Explicit user approval of merge, including automatic deployment risk. Keep PR draft and do not merge/deploy until these gates are resolved or user explicitly accepts documented limitations.

Settings display current capabilities and rating weights; account permissions are managed in the existing admin system. Academy remains deferred. Desktop/mobile distinction is server session kind, not physical hardware identification. No live production verification claimed.

## Follow-up verification
Integration commit ab73495c includes current main c2ac2669 (no behind commits). Its four non-browser workflows completed successfully: quality (730 passed, 34 skipped), isolated PostgreSQL lifecycle, Sales PostgreSQL, Attendance PostgreSQL and Compose. Browser run 46272398293 was not complete at the time of this change. Added three browser scenarios for offline reconnect, lost acknowledgement reconciliation, and conflicting remote edits. Pending changes remain in memory; no durable offline storage is claimed. New commit must pass CI before acceptance.
