-- NULL preserves the historical cash-only basis until a manager saves membership.
-- [] explicitly excludes every method.
ALTER TABLE sales_order_type_settings
    ADD COLUMN IF NOT EXISTS hall_methods jsonb
    CHECK (hall_methods IS NULL OR jsonb_typeof(hall_methods) = 'array');
