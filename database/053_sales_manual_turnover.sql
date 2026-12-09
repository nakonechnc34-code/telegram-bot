-- Append-only history of manually recorded daily actuals. Frozen identifiers
-- preserve the audit trail even if an account or restaurant is later deleted.
CREATE TABLE IF NOT EXISTS sales_manual_turnover (
    revision BIGSERIAL PRIMARY KEY,
    restaurant_key TEXT NOT NULL,
    sale_date DATE NOT NULL,
    amount NUMERIC(14,2) NOT NULL CHECK (amount >= 0),
    note TEXT NOT NULL CHECK (length(btrim(note)) BETWEEN 1 AND 300),
    actor_id BIGINT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_sales_manual_turnover_day
    ON sales_manual_turnover (sale_date, restaurant_key, revision DESC);
