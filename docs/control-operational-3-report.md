# WOKKER CONTROL Operational 3.0 — implementation contract

Approved 2026-11-29. Design reference: WOKKER_CONTROL_Operational_v3.pdf (7 A4 pages in reference sample), SHA-256 18bd17760a5c49438e96f86d47b502e3dec71ee60afd3e69b475a9fbe3021721. Reference is held in the project conversation; do not commit real audit photos or employee data to GitHub. No production deployment or main merge without explicit approval.

## Layout reference
1. Cover: audit name, restaurant/time, dark score card, delta, violations/assessed/photos/rank metrics, management summary, section progress and comparison markers.
2. Dynamics: last five available checks (missing values explicitly missing), rank, mean and delta, section-level comparison.
3. Violations: repeat streak, critical priority, original question, comment and before photo.
4–5. Full checklist, grouped by section, status and attached photos. Paginate based on content.
6. Corrections: statuses, overdue flag, due date, before/after evidence and responsible party subject to authorization.
7. Confirmation: metadata, hidden guest identity, authenticated online report QR; status legend.
The sample's illustrative statuses, QR and incomplete historical figures are not production data.

## Phase 1 (this PR)
POST /api/control/checks/operational, existing CONTROL bearer session, no-store, completed checks only. Uses existing scoped check authorization and task evidence visibility; guest can read own checks only, no correction metadata. Read-only repeatable-read snapshot. Persisted weighted score remains unchanged, task status is live. History limited to same restaurant and exact template version, includes current audit, no future checks, no synthetic scores. Guest history additionally restricted to their own audits. No identity fields emitted. Existing report and photo API unchanged. No schema migration.

## Pending release gates
- Verify phase 1 CI and integration/security regressions. Reconcile report role matrix (HR network scope, authorized mobile correction evidence) explicitly before expanding rights; existing permissions are preserved at this stage.
- Establish stable comparable question mapping across revisions and repeat streaks; network comparison based on latest comparable audit per authorized restaurant in previous 90 days; missing data distinct from zero.
- Add privacy-reviewed metadata and free-text/photo safeguards; no raw guest identities or bearer tokens in links or PDF. Preserve existing permission checks for after evidence.
- Implement PDF renderer and pagination; compare rendered output with actual approved seven-page reference. No mock status, history, photos or QR in production.
- Integrate protected online route, QR and desktop/mobile download/print/share; authentication and fresh authorization for every request.
- Comprehensive unit, PostgreSQL, browser, visual and production readiness verification. Keep original audit facts immutable and update correction snapshot on regeneration.


## Phase 3 — comparison and repeats
Network ranking is restricted to sessions with existing network-wide scope. It uses the latest completed check per restaurant within 90 days of the selected audit, same immutable template version, cutoff by (completed_at,id). A later check never changes historical ranking; a latest unscored check is not substituted with an older score. Unscored restaurants are excluded from ranking and mean; zero is a valid score. Ties share rank. Section means average available section scores per restaurant equally. No other restaurant's answers, names or actor identifiers are emitted. Local and guest reports have no network aggregate until a separate access decision is approved.
Repeat analysis examines the selected and up to four previous checks for the same restaurant and exact template version. It reports known consecutive failures, distinguishes unknown prior answers and labels truncated streaks as lower bounds. Guest history remains personal; repeat analysis is not exposed to guests because their subset is not the restaurant's full history.
PDF now renders these aggregates and repeat labels; exact reference parity and real evidence remain pending. A real PostgreSQL integration test verifies version, time and role isolation. No changes to scoring or production database schema.
