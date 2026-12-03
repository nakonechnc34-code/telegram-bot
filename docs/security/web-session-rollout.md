# Web session migration — deployment gates

The migration replaces plaintext tokens in the existing primary key column. It is intentionally not reversible to plaintext. Old application instances cannot authenticate migrated sessions and may insert plaintext tokens. Do not use a rolling deployment with mixed versions.

## Before deployment
- Verify all session readers/writers, including direct SQL and external consumers.
- Pass PostgreSQL integration tests on the exact release commit, including migration re-run and revocation.
- Verify PostgreSQL supports built-in sha256(bytea), and measure migration locking on representative staging data.
- Verify the deployment platform can stop all old application instances before migration; otherwise redesign for a multi-phase rollout.
- Obtain explicit approval before merging because main triggers Amvera deployment.

## Deployment (only after approval)
- Schedule a maintenance window, stop all old writers and readers, and run the new application migration before accepting traffic.
- Verify no plaintext rows remain, existing test sessions work, new sessions work, logout revokes access, and all system entry points work.
- Never log raw tokens or stored hashes. Monitor aggregate errors only.

## Recovery
- Prefer a forward fix compatible with hashed storage. A previous binary is not a compatible rollback after migration.
- If reverting to the old binary is unavoidable, stop traffic and invalidate web sessions before restarting it; users must sign in again. Do not restore plaintext session tokens from backups merely to preserve login state.
- No production actions are authorized by this document.
