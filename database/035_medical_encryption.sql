-- Existing plaintext rows are retained for controlled offline conversion.
ALTER TABLE medical_documents ADD COLUMN IF NOT EXISTS encryption_key_id TEXT;
ALTER TABLE medical_documents ADD COLUMN IF NOT EXISTS encryption_nonce BYTEA;
ALTER TABLE medical_documents ADD COLUMN IF NOT EXISTS plaintext_size INTEGER;
ALTER TABLE medical_documents DROP CONSTRAINT IF EXISTS medical_documents_payload_check;
ALTER TABLE medical_documents DROP CONSTRAINT IF EXISTS medical_encryption_metadata_check;
ALTER TABLE medical_documents ADD CONSTRAINT medical_encryption_metadata_check CHECK (
    (encryption_key_id IS NULL AND encryption_nonce IS NULL AND plaintext_size IS NULL
        AND octet_length(payload) BETWEEN 1 AND 10485760)
    OR (encryption_key_id IS NOT NULL AND encryption_key_id ~ '^[A-Za-z0-9_-]{1,64}$'
        AND encryption_nonce IS NOT NULL AND octet_length(encryption_nonce)=12
        AND plaintext_size IS NOT NULL AND plaintext_size BETWEEN 1 AND 10485760
        AND octet_length(payload)=plaintext_size+16)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_medical_encryption_nonce
    ON medical_documents(encryption_key_id,encryption_nonce)
    WHERE encryption_key_id IS NOT NULL;
