# Security release audit

## Current integration status: NO-GO (2026-12-03)

- Active integration candidate: draft [PR #125](https://github.com/nakonechnc34-code/telegram-bot/pull/125). The baseline `70749408137192b7f2178c59a51938e11059c825` incorporated current `main` after [PR #139](https://github.com/nakonechnc34-code/telegram-bot/pull/139) without changing the branch's file tree.
- At that baseline, seven GitHub Actions workflows passed. In [Secret scan](https://github.com/nakonechnc34-code/telegram-bot/actions/runs/47042899700/job/144035449280), strict scanning of the PR commits passed; full-history scanning failed. These results belong to the baseline, not to any subsequent commit.
- PR #139 delivered the browser subscription update, not key replacement. Key status and real delivery after rotation have not been verified. Do not copy secret material into this record or suppress outstanding historical findings.
- Before release: re-check the exact candidate SHA; document provider-side key status, authorized attachment inventory, medical encryption and ClamAV on staging, and recovery on an isolated copy. Keep the candidate draft until these gates and separate merge approval are addressed.

## Historical stage 43 snapshot

## Decision: NO-GO

Observed PR 106 head 0ed3998aac6b26e8e600b1a55a6cef74cb7fcb7c was open,
draft, unmerged, and reported mergeable=false. Comparison with actual main
adfe30b2c03f2b656b3b9e74b7e25fef5eb94ba9 (merge base
b6c8464e12aef0f0084659928a4522f7bb8df300) showed 158 branch-only
commits, 190 main-only commits, and 66 changed branch files.
Six paths changed on both sides: app.py, frontend/admin.js, routes/core.py,
routes/users.py, tests/test_security_regressions.py, tests/test_workspace_postgres.py.
This overlap is not an exhaustive line-level conflict report.

No PR-triggered workflow runs or combined status checks were returned for
the observed head. Do not equate missing checks with success or assume
why Actions did not run. Earlier historical green checks do not certify
later commits. The five historical secret findings remain unresolved.

## Corrections during this review

- Install legacy attachment invalidation triggers after content compatibility
  migration 003 so legacy schemas gain restaurant scope columns first.
- Staging seed credentials require a private operator-owned directory
  outside the checkout; exclusive creation and no-follow prevent overwriting.
  A failed or ambiguous database commit leaves the private file for reconciliation.
- Restricted API errors no longer emit exception details, request paths or
  tracebacks via the application error handler, including in staging.
  Regression tests were added; execution not yet verified.

## Required gates

1. Build a separate integration branch from actual main; preserve every
   main-only feature and reconcile the six overlapping paths manually.
   Check migration filenames and dependencies (main includes CONTROL
   migrations 026 through 029; these have distinct filenames from the
   security migrations). Never replace main files with stale branch copies.
2. Run the entire merged candidate suite on its exact SHA, including clean
   and upgraded PostgreSQL, browser tests, Compose, actual ClamAV protocol
   tests and backup restoration. Validate current data schema, migration
   repeatability and full deployment startup, not just individual SQL files.
3. Review authorization of all registered attachment references at material
   mutation time; author-based reference checks alone are not sufficient
   against reassignment by editors. Review newly uploaded Academy files
   and explicit legacy attachment approvals; inventory before enabling
   default deny for existing files. Verify legitimate staff access.
4. Rehearse hashed-session transition without mixed application versions;
   verify logout, password changes, legacy callers and all download clients.
   Resolve absolute lifetime and account-lockout tradeoffs before declaring
   authentication hardened.
5. Provision isolated ClamAV and medical encryption keys outside Git; test
   current signature updates, fail-closed behavior, encrypted PDF handling,
   real-world file limits, concurrent scans, rotation and backup recovery.
   Medical file payload encryption does not cover metadata, database dumps
   made before conversion, or downloaded files. Set retention and deletion
   policy and assess access for departed staff and employee self-service.
6. Rotate/revoke the exposed historical VAPID material as applicable,
   verify browser mapping-key restrictions and record evidence. Do not
   silence unresolved findings or rewrite shared history without approval.
7. Test current role boundaries, approved monitoring response targets,
   incident lifecycle and notification cleanup. No external delivery exists.
   Review production error telemetry, proxy logs, DB logs, and backup
   access policies; application error sanitization alone is insufficient.
8. Obtain explicit release approval for the tested integration SHA,
   accounting for main-triggered Amvera automatic deployment.

This is a partial static review and release gate, not a penetration test
or a validated deployment. No staging or Production database or service
was accessed or changed.
