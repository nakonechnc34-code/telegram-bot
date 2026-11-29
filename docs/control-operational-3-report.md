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


## Phase 4 — photo evidence and authenticated PDF
POST /api/control/checks/operational/pdf accepts only a check ID as the data selector and uses the same completed-check authorization, snapshot and task visibility as Operational JSON. It generates PDF bytes in a worker thread; no disk storage, external URL fetch, user-supplied photo selection, public link or identity metadata. Before evidence comes only from the selected check; after evidence only from authorized tasks of that check. The PDF embeds all original question photos and the latest correction photo for each visible task; additional correction photos (up to existing 100-ID query limit per task) are indicated by count. Missing/invalid evidence is marked explicitly; raster files are decoded and re-encoded as bounded JPEG without original metadata, no image modification other than orientation, transparency handling and scaling. Content is not guaranteed anonymous if identities are visible in pixels or audit comments; existing privacy policies and final review remain required.
Maximum 200 selected images and 40 MiB original binary payload per PDF; oversized reports return 413 before binary reads, rather than silently dropping evidence. Before/after photo ID namespaces are separate. Existing task privileges are not expanded. Tests cover generated PDF images, metadata, limits, real database scope, reassignment, invalid sessions and arbitrary photo selectors. Secure QR and frontend integration remain pending; visual parity is not yet accepted.


## Phase 5 — protected online reader and QR
Canonical locator: https://wokkeruser.ru/control/operational#id=<check-id>. The numeric ID is a locator, not a credential; the fragment is not sent to the server in the initial page request. QR and clickable PDF annotation are generated locally from the server-validated ID, never from Host, proxy headers, client URLs or session tokens. The public HTML shell contains no report data. It requires a CONTROL session and calls existing scoped POST APIs for report, before/after photos and PDF; a recipient needs their own authorized account. Login uses existing desktop/mobile endpoints. Revoked sessions and out-of-scope checks fail closed. No new public bearer share mechanism and no role expansion. The reader preserves bigint IDs exactly, renders untrusted text with textContent, clears report content on reload/session failure/pagehide, and uses no-store API requests. Static shell has noindex/no-referrer, strict page-specific CSP and existing frame denial. Service workers do not cache this route or API. This does not revoke a previously downloaded PDF or prevent screenshots. No production deployment. QR scanning, real route authorization, browser login/download and final device verification must pass before release.
