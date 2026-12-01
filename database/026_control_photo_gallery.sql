-- Preserve existing photo IDs and legacy slot-zero uploads.
ALTER TABLE control_check_photos ADD COLUMN IF NOT EXISTS gallery_slot SMALLINT NOT NULL DEFAULT 0 CHECK (gallery_slot BETWEEN 0 AND 4);
CREATE UNIQUE INDEX IF NOT EXISTS control_check_photos_gallery_slot_uidx ON control_check_photos(check_id, question_key, gallery_slot);
-- Keep the legacy unique constraint until all upload and report consumers are migrated.
