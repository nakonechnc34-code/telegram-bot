ALTER TABLE medical_documents ADD COLUMN IF NOT EXISTS reference_kind TEXT;
ALTER TABLE medical_documents ADD COLUMN IF NOT EXISTS reference_id INTEGER;
ALTER TABLE medical_documents ADD COLUMN IF NOT EXISTS reference_name TEXT;
ALTER TABLE medical_documents ADD COLUMN IF NOT EXISTS replaces_id UUID REFERENCES medical_documents(id) ON DELETE RESTRICT;
ALTER TABLE medical_documents DROP CONSTRAINT IF EXISTS medical_reference_check;
ALTER TABLE medical_documents ADD CONSTRAINT medical_reference_check CHECK (
    (reference_kind IS NULL AND reference_id IS NULL AND reference_name IS NULL)
    OR (reference_kind IS NOT NULL AND reference_kind IN ('doctor','test','vaccine')
        AND reference_id IS NOT NULL AND reference_id > 0 AND reference_name IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_medical_document_single_successor
    ON medical_documents(replaces_id) WHERE replaces_id IS NOT NULL;
ALTER TABLE medical_document_audit DROP CONSTRAINT IF EXISTS medical_document_audit_action_check;
ALTER TABLE medical_document_audit ADD CONSTRAINT medical_document_audit_action_check
    CHECK (action IN ('upload','list','download','replace'));
