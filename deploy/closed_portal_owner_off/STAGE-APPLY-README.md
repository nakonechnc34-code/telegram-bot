# Exact #1009 stage apply operator (OFF unless explicitly authorized)

Only after the actual source/historical catalog #1005 and #1009 REVIEW
succeeded on the independently verified protected target. Read-only review
receipt must contain exact stage plan and pre-metadata pin. Owner authority
fresh, old policy receipt exact, all application/user/role/ACL writers frozen.
Ask user to approve this exact plan for four NOLOGIN LIMIT0 roles, separate
central_pilot views/private sessions/revocation trigger; no LOGIN/HBA, no
password change, no existing legacy session cleanup, no public deployment.

Capture separate exact owner approval in root0600 file, not just an old
history receipt: format=WOKKER_NATIVE_STAGE_EXACT_APPLY_APPROVAL_V1,
scope=FOUR_NOLOGIN_NATIVE_OWNER_STAGE_ONLY, explicit_apply_approval=true,
approved_plan_pin=exact review plan, stage_review_receipt_sha256=exact review
file SHA, owner_authority_receipt_sha256=fresh authority file SHA,
writer_freeze_confirmed=true (actual independent operator verification),
message_reference=actual verified owner approval, confirmed_at=actual
timestamp with timezone after the review and within 30 minutes. Never
self-issue or reuse earlier approval. Root-only private files, exact SHA
original stage SQL from #1009.

After explicit approval, one invocation:
`python3 -I -B apply_reviewed_native_stage.py --review PRIVATE_REVIEW --owner-receipt PRIVATE_1038 --policy-receipt PRIVATE_1046 --fresh-owner-receipt PRIVATE_FRESH_AUTHORITY --approval-receipt PRIVATE_EXACT_APPROVAL --sql-dir PRIVATE_PINNED_SQL --receipt NEW_PRIVATE_DIR/applied-stage.json --apply-exact-reviewed-plan`

Original #1009 transaction checks exact current catalog and plan, separately
approved plan/receipt SHA, creates only four NOLOGIN roles and private stage.
A local outcome receipt is reserved before the one invocation. Any ambiguous
failure requires exact read-only target verification before any retry.
Success output fixed marker, exit78 deliberately leaves separate runtime
role/peer/HBA and private login approval HOLD. No real host in this PR.
