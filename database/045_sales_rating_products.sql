CREATE TABLE IF NOT EXISTS sales_rating_product_settings (
    category text PRIMARY KEY CHECK (category IN ('starters', 'extras', 'topping', 'lemonades')),
    product_ids uuid[] NOT NULL CHECK (cardinality(product_ids) <= 300),
    revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
    updated_by bigint NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
