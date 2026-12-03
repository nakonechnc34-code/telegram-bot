-- No automatic grants: mutable content references do not establish provenance.
CREATE TABLE IF NOT EXISTS protected_legacy_upload_grants (
    filename TEXT NOT NULL,
    material_kind TEXT NOT NULL CHECK (material_kind IN ('news', 'standard', 'academy')),
    material_id BIGINT NOT NULL CHECK (material_id > 0),
    approved_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (filename, material_kind, material_id),
    CHECK (length(filename) BETWEEN 1 AND 255 AND filename NOT IN ('.', '..'))
);
