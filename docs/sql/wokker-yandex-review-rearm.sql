-- Manual isolated migration for existing #575 review schema.
-- Existing epochs retain data, but NULL proof means fail closed until explicit owner re-arm.
BEGIN;
ALTER TABLE wokker_vendor_reviews.source_status ADD COLUMN IF NOT EXISTS proof_generation uuid;
COMMIT;
