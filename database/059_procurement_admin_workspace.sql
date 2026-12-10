ALTER TABLE procurement_suppliers ADD COLUMN IF NOT EXISTS archived_at timestamptz;
CREATE INDEX IF NOT EXISTS procurement_batches_territory_delivery
    ON procurement_batches (territory_id,delivery_date DESC,id DESC);
