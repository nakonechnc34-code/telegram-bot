CREATE TABLE IF NOT EXISTS protected_legacy_upload_audit (
    id BIGSERIAL PRIMARY KEY,
    actor_id BIGINT NOT NULL,
    filename TEXT NOT NULL,
    material_kind TEXT NOT NULL CHECK (material_kind IN ('news', 'standard', 'academy')),
    material_id BIGINT NOT NULL CHECK (material_id > 0),
    action TEXT NOT NULL CHECK (action IN ('approve', 'revoke')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_legacy_upload_audit_target
    ON protected_legacy_upload_audit(filename, material_kind, material_id, id);
