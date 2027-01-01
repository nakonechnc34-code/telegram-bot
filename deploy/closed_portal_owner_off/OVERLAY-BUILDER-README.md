# Exact private owner overlay BUILD ONLY
After prior physical #1017 full portal image and exact independent local
configuration ID are verified; no network pull/build or container start.
Source checkout must contain exact #1051 commit, all 8 runtime files checked
against Git blob pins. No test/docs/worktree extras, no new dependencies.
Inert default ENTRYPOINT runs original HOLD launcher, actual guarded private
runtime requires explicit override and separately approved peer/authority.

Root new empty dir 0700, existing verified local base tag config ID:
`python3 -I -B build_private_owner_overlay.py --source-git PRIVATE_CHECKOUT --base-tag EXACT_LOCAL_1017_TAG --expected-base-id sha256:VERIFIED_ID --output-dir NEW_EMPTY_0700 --build-only`
Never overwrite existing new tag. Fixed tag, exact source and base pin,
Docker build network none/pull false, no RUN; metadata check inert entry,
no ports/volumes and container inventory unchanged. New protected receipt.
Exit 78 deliberately remains HOLD for actual role/HBA/private credential
smoke. This is source/build-only candidate; actual VPS not accessed by CI.

If actual independently approved owner Sales mount is later required, separate
reviewed overlay with exact Sales peer source/receipt. Never substitute a
partial fixture or unreviewed newer source.
