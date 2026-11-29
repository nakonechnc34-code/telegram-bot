# WOKKER CONTROL — release security checklist

Do not merge or deploy without explicit approval. The integrated release is draft PR #96, targeting main from integration/wokker-control-release. PRs #83 and #85 are predecessor branches, not separate release candidates.

## Required environment checks (staging first)
- Configure CONTROL_GUEST_ALIAS_SECRET as a stable, independently generated cryptographically random secret (at least 32 random bytes). Never commit or log it. Missing secret prevents anonymous guest assignment. Rotation invalidates previously displayed aliases; reload directory before assigning.
- Verify TRUSTED_PROXY_NETWORKS against the actual ingress topology; do not trust arbitrary clients or broad networks. Confirm ingress overwrites forwarded headers and direct access is restricted.
- Require HTTPS and verify no-store responses for authenticated CONTROL endpoints, including photos.
- Verify database credentials have only required privileges; restrict access to guest identity history, backups and logs.
- Confirm rate limits under actual ingress and worker topology. In-memory limits are per process.
- Confirm RUN_MIGRATIONS and database backup/restore procedure; test the complete application startup migration sequence on a staging copy, including CONTROL 007–019 and attendance 007–022. Index creation can lock writes; schedule maintenance if needed.
- Verify guest role, HR, super admin, TU, US and revoked accounts on staging. Check historical identity redaction and guest alias assignment.
- Verify physical mobile devices, interrupted connections and concurrent users.
- Confirm monitoring of HTTP 5xx, latency, database connections and migration failures without logging tokens or guest identities.

## Rollback
Record deployed commit and migration state, take a verified backup before rollout, and rehearse application rollback on staging. Do not drop identity history or restore over live data without an approved recovery plan.

## Known limitations
SQL benchmarks are not end-to-end concurrent load tests. Free text and photo pixels may contain identifying information. Historical names changed before identity capture may not be recoverable. Production configuration and actual ingress have not been verified by repository CI.

## Integration verification record

Code revision 4b99d0c70f3c635d3e78a798cdc2a643421ce7ec, based on main 762d08a3a4295324a8ad840f88af643789889f3c.

- Quality and security: https://github.com/nakonechnc34-code/telegram-bot/actions/runs/46237855595
- Attendance PostgreSQL: https://github.com/nakonechnc34-code/telegram-bot/actions/runs/46237856065
- Attendance Compose smoke: https://github.com/nakonechnc34-code/telegram-bot/actions/runs/46237855509
- Admin browser smoke: https://github.com/nakonechnc34-code/telegram-bot/actions/runs/46237855608

All four completed successfully. Python: 565 passed, 22 skipped, one warning; attendance PostgreSQL uses a separate database-backed job. The actual startup migration sequence ran twice successfully on disposable PostgreSQL. Dependency audit found no known vulnerabilities. Historical Sales uploader and employee-name redaction tests passed. Redaction of imported employee names matches complete normalized names/logins; it does not guarantee anonymization of arbitrary text, abbreviations, or images.

## Release decision

- Recheck CI and mergeability for the final PR head, not merely the above revision.
- Verify staging and production configuration without exposing credentials; verify current backup and restore plan before deployment.
- No production backup, production migration, Amvera configuration change or production rollout has been performed by this integration verification.
- Explicit user approval is required before merging to main; merging triggers the configured Amvera automatic deployment.
- Do not merge predecessor PRs independently after the integrated release.
