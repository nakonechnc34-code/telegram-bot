CREATE TABLE IF NOT EXISTS medical_documents (
    id UUID PRIMARY KEY,
    employee_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    uploaded_by BIGINT REFERENCES users(user_id) ON DELETE SET NULL,
    media_type TEXT NOT NULL CHECK (media_type IN ('application/pdf','image/jpeg','image/png')),
    payload BYTEA NOT NULL CHECK (octet_length(payload) BETWEEN 1 AND 10485760),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_medical_documents_employee
    ON medical_documents(employee_id, created_at DESC);
CREATE TABLE IF NOT EXISTS medical_document_audit (
    id BIGSERIAL PRIMARY KEY,
    actor_id BIGINT NOT NULL,
    employee_id BIGINT NOT NULL,
    document_id UUID,
    action TEXT NOT NULL CHECK (action IN ('upload','list','download')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_medical_document_audit_employee
    ON medical_document_audit(employee_id, id DESC);
