ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS draft_payload JSONB;
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS draft_revision BIGINT NOT NULL DEFAULT 0 CHECK (draft_revision >= 0);
