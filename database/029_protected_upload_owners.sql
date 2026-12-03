-- Existing uploads deliberately remain unclassified; do not guess owners.
CREATE TABLE IF NOT EXISTS protected_uploads (
    filename TEXT PRIMARY KEY,
    owner_id BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (filename ~ '^[0-9a-f]{32}[.][a-z0-9]+$')
);
CREATE INDEX IF NOT EXISTS idx_protected_uploads_owner
    ON protected_uploads(owner_id);
