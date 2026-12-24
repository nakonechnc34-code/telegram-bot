-- Manual isolated migration for existing #575 review schema.
-- Existing epochs retain data, but NULL proof means fail closed until explicit owner re-arm.
BEGIN;
ALTER TABLE wokker_vendor_reviews.source_status ADD COLUMN IF NOT EXISTS proof_generation uuid;
CREATE TABLE IF NOT EXISTS wokker_vendor_reviews.source_proof_gate(
 source text PRIMARY KEY CHECK(source IN ('vendor','maps')),
 observed_generation uuid,
 owner_id bigint CHECK(owner_id>0),
 observed_at timestamptz NOT NULL,
 CHECK ((observed_generation IS NULL)=(owner_id IS NULL))
);
ALTER TABLE wokker_vendor_reviews.source_proof_gate ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_vendor_reviews.source_proof_gate FROM PUBLIC;
COMMIT;
