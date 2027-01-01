# Historical #969 private owner evidence recovery only
This tool does not authorize or start a new pilot; the old manifest must have
expired. It checks exact historical contract format, root-private file and
directory permissions, SHA chain for prior owner/consent/source receipts,
stable principal and old canonical-session evidence across those receipts.
It does not read the previous archive, keys or passwords, or print identifiers.
The single local PostgreSQL query is read-only and mirrors #1005 active
unique-owner aggregate on the pinned protected target, no verifier query.
A new receipt is exclusively created mode 0600 in a separate root-private
directory, never overwriting prior evidence. Stdout only fixed markers.

Review on the already independently verified protected target:
`python3 -I -B recover_historical_owner.py --directory PRIVATE_969_DIR --manifest manifest2.json --target-system-id INDEPENDENT_ID --target-db-oid INDEPENDENT_OID --receipt PRIVATE_NEW_DIR/owner-historical-recovery.json`
Supply `--expected-manifest-sha` with the independently retained previous
operator pin when present. Without the prior external pin the script reports
CHAIN_SELF_MATCH_ONLY; no prior authority freshness or authenticity is claimed.
Exit code 78 is deliberate HOLD even after match. Never use as an apply receipt.

Review remaining evidence: prior authoritative deployed Amvera revision and
exact six normalized policy flags (only those fields, never export secrets),
fresh owner authorization for the new portal scope and exact #998 actual
catalog/ACL baseline. #1005 read-only gate and #1009 review remain separate.
If external manifest pin or current policy provenance is missing, no DDL,
LOGIN, HBA, deployment, actual owner credential test or module launch.
