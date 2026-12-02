-- Separate private documents; never join to report photos or PDF evidence.
CREATE TABLE IF NOT EXISTS control_check_receipts (
    check_id BIGINT PRIMARY KEY REFERENCES control_checks(id) ON DELETE RESTRICT,
    content_type TEXT NOT NULL CHECK (content_type IN ('image/jpeg','image/png')),
    content BYTEA NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 5242880),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Retain only deletion metadata, never a copy of the deleted document.
CREATE TABLE IF NOT EXISTS control_receipt_deletions (
    id BIGSERIAL PRIMARY KEY,
    check_id BIGINT NOT NULL,
    actor_id BIGINT NOT NULL,
    receipt_created_at TIMESTAMPTZ NOT NULL,
    deleted_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
