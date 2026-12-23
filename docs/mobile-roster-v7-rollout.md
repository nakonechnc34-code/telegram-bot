# Mobile schedule V7: rollout and rollback

Approved mobile-only territory, restaurant detail and shift-manager plan screens. Existing desktop planning/editor, personal schedule API and publication/mutation rights are unchanged. No database migration or provider calls are introduced. New endpoints share a strict authenticated read-only projection:

- PWA POST /api/portal/employee/mobile/team-schedule-v7
- Android POST /api/wokker/native/v1/team-schedule-v7
- Body date (ISO MSK day), optional restaurant (exact key), optional plan_only:true. Date window is today - 7 through end of next week; future facts never returned.
- Territory summary only restaurant key/name, distinct visible planned employee count, confirmed distinct employee count, attendance state, snapshot observation time. No employee names/IDs in territory results. Partial count is a lower bound, unknown is null; verified empty only when all visible planned IDs are covered and provider count reconciles.
- Selected restaurant returns published shift projections and positive, exact-generation cached attendance (when authorized), summary, today. Shift-manager request without restaurant gives own point directly; no facts, no foreign point, no editor access.
- Exclude office, closed restaurants, guest and standards identities; current role, valid session and assignments checked under locks; revoked session/assignment prevents subsequent reads. Existing provider cache exact digest, freshness and mapping generation remain mandatory. Reviewed link overlay is not yet batched: facts unavailable rather than stale/base-only output when overlay enabled.

## Release settings (explicit release authorization required)

Existing WOKKER_SCHEDULE_SUPERVISOR_ROSTER, WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED, publication_start, existing session, native and iiko gates remain required. Do not change their values. New switches default off:
- WOKKER_SCHEDULE_ROSTER_V7_ENABLED=1: new manager roster UI/API for TU (territory), HR, project manager and owner (network). Legacy routes remain available.
- WOKKER_SCHEDULE_ROSTER_V7_MANAGER_PLAN_ENABLED=1: shift manager only own assigned active point, plan-only. Without assignment/active point direct detail denied.
- WOKKER_SCHEDULE_ROSTER_V7_SUPERVISOR_FACTS_ENABLED=1: requires explicit rollout approval. TU obtains cached facts only for authorized territory; HR/RP only active network. Superadmin continues existing snapshot pilot, respecting existing iiko and native gates. Never enabled for shift manager/employee/guest/standards.
- Leave iiko sync frequency and limits unmodified. No foreground provider requests; one batched publication read, bounded mapped-worker read and batched exact snapshot read per territory request. Query statement timeout 500ms, lock timeout 100ms; no guessed counts or partial plan rows after timeout.

Rollback: disable V7 flag to restore legacy supervisor screen; disable manager-plan flag to remove only new own-point roster; disable supervisor-facts flag to revoke new non-owner factual access. Leave existing planner, personal schedule, database and iiko scheduler unchanged. Confirm target Amvera commit and exact CI prior to release. Confirm one scope per role and fresh/stale/partial states on a phone; no manual provider retries or broad historical reload. Android old client falls back to existing screens if root capability missing. Physical device latency and device-specific visual fidelity must be measured after authorized installation.
