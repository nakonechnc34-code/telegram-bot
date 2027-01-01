# Compact alternate read-only owner review chain
For the case of unavailable old raw #998/#991 receipts only, use exact #1052
source-derived new catalog baseline, protected prior user TEMP approval and
completion references, #1038 owner recovery and #1046 old policy receipt.
The wrapper runs exact #1052 source requalification and exact #1005 in one
invocation; original #1005 recomputes pins and checks native role/catalog and
unique owner. If separate fresh owner confirmation receipt is supplied,
runs exact #1009 REVIEW only, producing plan digest. No apply or role/HBA/host
changes, no raw identifiers in argv/stdout. Exit 78 deliberately remains HOLD.

Use root-private 0600 exact SQL files (#1052 requalification, #1005 gate,
optional #1009 stage), protected receipts and new exclusive output. Example:
`python3 -I -B review_requalified_owner.py --sql-dir PRIVATE_SQL --owner-receipt PRIVATE_1038 --policy-receipt PRIVATE_1046 --target-system-id INDEPENDENT_ID --target-db-oid INDEPENDENT_OID --receipt NEW_PRIVATE_DIR/review.json --prior-temp-approval-ref EXACT_VERIFIED_USER_MESSAGE_REF --prior-temp-completion-ref EXACT_VERIFIED_COMPLETION_REF --attest-requalification`

Optional `--fresh-owner-receipt` matches #1049 documented local format that
requires fresh user authority and explicit scope for review only. No raw
historical inventory is claimed or self-issued. New source-derived semantic
proof and prior TEMP evidence mandatory; actual target review/pins must be
retained privately. Separate user approval of exact #1009 apply plan then
separate scoped HBA/role activation and private credential smoke.
