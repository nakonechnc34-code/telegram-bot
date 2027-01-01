# Exact owner catalog review helper OFF

Requires independently retained historical pre-TEMP #998 inventory JSONL,
#991 actual protected catalog detail (pipe fields), #1038 private historical
owner recovery and #1046 old effective policy receipt. No new pins are
self-issued. Compare current post-TEMP ACL, role/membership catalogs and
user trigger digest to previous separately reviewed baselines. If the iiko
runtime introduces a reachable role or any role/catalog drift, original
strict native admission stays HOLD; do not remove or bypass that role.

Copy exact pinned four public SQL files listed in the helper into a private
directory (0600 files); no replacement code or arbitrary SQL.
`python3 -I -B review_native_owner_catalog.py --sql-dir PRIVATE_SQL_DIR --prior-temp-inventory PRIOR_998_JSONL --prior-catalog-detail PRIOR_991_DETAIL --owner-receipt PRIVATE_1038_RECEIPT --policy-receipt PRIVATE_1046_RECEIPT --target-system-id VERIFIED_ID --target-db-oid VERIFIED_OID --receipt NEW_PRIVATE_DIR/review.json`

Runs only read-only current inventory/detail/gate, transmits private owner
variables in psql stdin, never argv, no raw row/identity output. Exit 78 is
deliberate HOLD after success. Receipt includes exact gate evidence but no
owner UID or login pin duplicated.

Optional stage REVIEW only: after fresh owner confirmation for the new
restricted owner scope, a separately captured private root0600 authority
receipt with fields format=WOKKER_OWNER_AUTHORITY_FOR_NATIVE_STAGE_V1,
owner_uid, owner_login_pin, historical_owner_recovery_sha256,
fresh_owner_confirmation=true, scope=OWNER_ONLY_NATIVE_STAGE_REVIEW,
approval_for_apply=false, exact source message_reference and confirmed_at
(with timezone, within 30 minutes). Pass `--fresh-owner-receipt PRIVATE_FILE`.
Review only emits private PLAN_SHA256; separate explicit approval required
for exact #1009 apply. No HBA/LOGIN/public TLS/domain/DB writes in this helper.
No prior inventory/catalog receipt means HOLD, not a self-pinned bypass.
