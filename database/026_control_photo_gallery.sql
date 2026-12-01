-- Preserve existing photo IDs and legacy slot-zero uploads.
ALTER TABLE control_check_photos ADD COLUMN IF NOT EXISTS gallery_slot SMALLINT NOT NULL DEFAULT 0 CHECK (gallery_slot BETWEEN 0 AND 4);
CREATE UNIQUE INDEX IF NOT EXISTS control_check_photos_gallery_slot_uidx ON control_check_photos(check_id, question_key, gallery_slot);
-- The replacement unique index already protects all legacy slot-zero rows.
ALTER TABLE control_check_photos DROP CONSTRAINT IF EXISTS control_check_photos_check_id_question_key_key;

-- Last successful upload operation, used only for safe network retries.
ALTER TABLE control_check_photos ADD COLUMN IF NOT EXISTS upload_request_id TEXT;
