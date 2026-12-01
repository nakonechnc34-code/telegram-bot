CREATE TABLE IF NOT EXISTS medical_scan_audit (
    id BIGSERIAL PRIMARY KEY,
    actor_id BIGINT NOT NULL,
    employee_id BIGINT NOT NULL,
    document_id UUID,
    operation TEXT NOT NULL CHECK (operation IN ('upload','download')),
    verdict TEXT NOT NULL CHECK (verdict IN ('blocked','unavailable')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_medical_scan_audit_employee
    ON medical_scan_audit(employee_id,id DESC);
