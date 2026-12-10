-- A manual confirmation is distinct from downloading an Excel file or sharing access.
ALTER TABLE procurement_batches ADD COLUMN IF NOT EXISTS sent_at timestamptz;
ALTER TABLE procurement_batches ADD COLUMN IF NOT EXISTS sent_by bigint
    CHECK ((sent_at IS NULL AND sent_by IS NULL) OR
           (sent_at IS NOT NULL AND sent_by IS NOT NULL AND finalized_at IS NOT NULL));
CREATE INDEX IF NOT EXISTS procurement_orders_restaurant_history
    ON procurement_orders (restaurant_key, delivery_date DESC, supplier_id);

-- Suppliers can use the same template, but each restaurant has one choice per template.
CREATE TABLE IF NOT EXISTS procurement_restaurant_suppliers (
    restaurant_key text NOT NULL REFERENCES restaurants(key) ON DELETE CASCADE,
    template_id integer NOT NULL REFERENCES procurement_templates(id),
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    changed_by bigint NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (restaurant_key, template_id)
);
CREATE INDEX IF NOT EXISTS procurement_restaurant_suppliers_supplier
    ON procurement_restaurant_suppliers (supplier_id);

-- New companies are opt-in per restaurant; legacy supplier choices stay unchanged
-- until their shared template is explicitly enabled.
CREATE TABLE IF NOT EXISTS procurement_template_routing (
    template_id integer PRIMARY KEY REFERENCES procurement_templates(id),
    default_supplier_id integer NOT NULL REFERENCES procurement_suppliers(id)
);
