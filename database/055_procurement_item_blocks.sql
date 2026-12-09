CREATE TABLE IF NOT EXISTS procurement_item_blocks (
    supplier_id integer NOT NULL REFERENCES procurement_suppliers(id),
    sku text NOT NULL,
    changed_by bigint NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (supplier_id, sku)
);
