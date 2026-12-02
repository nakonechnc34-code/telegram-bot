-- Upload the receipt before final submission. Drafts are private per executor.
CREATE TABLE IF NOT EXISTS control_draft_receipts (
 check_id BIGINT NOT NULL REFERENCES control_checks(id) ON DELETE CASCADE,
 user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
 receipt_key TEXT NOT NULL CHECK(length(receipt_key)=32),
 content_type TEXT NOT NULL CHECK(content_type IN ('image/jpeg','image/png')),
 content BYTEA NOT NULL CHECK(octet_length(content) BETWEEN 1 AND 5242880),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(check_id,user_id)
);
