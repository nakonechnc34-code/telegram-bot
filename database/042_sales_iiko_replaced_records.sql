-- Keep prior file-import rows for controlled recovery; not part of live Sales totals.
CREATE TABLE IF NOT EXISTS sales_iiko_replaced_records (
    original_id INTEGER PRIMARY KEY,
    restaurant_key TEXT NOT NULL,
    sale_date DATE NOT NULL,
    replaced_by BIGINT NOT NULL,
    replaced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    original_row JSONB NOT NULL
);
