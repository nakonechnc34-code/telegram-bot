-- Keep cancelled rows and already issued batches intact. A replacement has its
-- own batch when the original slot cannot be reused.
ALTER TABLE procurement_batches ADD COLUMN IF NOT EXISTS replacement_for text;
CREATE UNIQUE INDEX IF NOT EXISTS procurement_one_regular_batch
    ON procurement_batches (territory_id, supplier_id, delivery_date)
    WHERE replacement_for IS NULL;
ALTER TABLE procurement_batches
    DROP CONSTRAINT IF EXISTS procurement_batches_territory_id_supplier_id_delivery_date_key;

CREATE UNIQUE INDEX IF NOT EXISTS procurement_one_active_order
    ON procurement_orders (supplier_id, delivery_date, restaurant_key)
    WHERE cancelled_at IS NULL;
ALTER TABLE procurement_orders
    DROP CONSTRAINT IF EXISTS procurement_orders_supplier_id_delivery_date_restaurant_key_key;
