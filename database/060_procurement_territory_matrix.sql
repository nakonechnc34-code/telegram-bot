ALTER TABLE procurement_orders ADD COLUMN IF NOT EXISTS created_by_territory boolean NOT NULL DEFAULT false;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid='procurement_orders'::regclass
                      AND conname='procurement_orders_delivery_cascade_fkey') THEN
        ALTER TABLE procurement_orders
            DROP CONSTRAINT IF EXISTS procurement_orders_batch_id_supplier_id_delivery_date_fkey;
        ALTER TABLE procurement_orders
            ADD CONSTRAINT procurement_orders_delivery_cascade_fkey
            FOREIGN KEY (batch_id,supplier_id,delivery_date)
            REFERENCES procurement_batches(id,supplier_id,delivery_date) ON UPDATE CASCADE;
    END IF;
END $$;

CREATE TABLE IF NOT EXISTS procurement_delivery_audit (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id bigint NOT NULL REFERENCES procurement_batches(id),
    old_delivery_date date NOT NULL,
    new_delivery_date date NOT NULL,
    actor_id bigint NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now()
);
