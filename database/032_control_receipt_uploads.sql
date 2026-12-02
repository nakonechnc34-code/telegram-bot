-- One unfinished transfer per audit and executor; never published as evidence.
CREATE TABLE IF NOT EXISTS control_receipt_uploads (
 check_id BIGINT NOT NULL REFERENCES control_checks(id) ON DELETE CASCADE,
 user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
 receipt_key TEXT NOT NULL CHECK(receipt_key ~ '^[0-9a-f]{32}$'),
 expected_key TEXT CHECK(expected_key ~ '^[0-9a-f]{32}$'),
 total_bytes INTEGER NOT NULL CHECK(total_bytes BETWEEN 1 AND 5242880),
 content BYTEA NOT NULL CHECK(octet_length(content) BETWEEN 1 AND total_bytes),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY(check_id,user_id)
);
CREATE INDEX IF NOT EXISTS control_receipt_uploads_updated_idx ON control_receipt_uploads(updated_at);
DELETE FROM control_receipt_uploads WHERE updated_at < NOW() - INTERVAL '1 day';
