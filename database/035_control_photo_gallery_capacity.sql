-- Existing slots, IDs, report history and the unique slot index are preserved.
-- The old constraint already validated existing slots. Avoid a table scan on release.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'control_check_photos'::regclass
          AND conname = 'control_check_photos_gallery_slot_nonnegative'
    ) THEN
        ALTER TABLE control_check_photos
            ADD CONSTRAINT control_check_photos_gallery_slot_nonnegative CHECK (gallery_slot >= 0) NOT VALID;
    END IF;
END $$;
ALTER TABLE control_check_photos DROP CONSTRAINT IF EXISTS control_check_photos_gallery_slot_check;
