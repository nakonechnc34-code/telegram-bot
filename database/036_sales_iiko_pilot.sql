-- Source ownership and scheduling are separate from Excel report metadata.
CREATE TABLE IF NOT EXISTS sales_iiko_schedule (
    restaurant_key TEXT PRIMARY KEY REFERENCES restaurants(key),
    next_attempt TIMESTAMPTZ NOT NULL,
    attempt_id UUID NOT NULL,
    state TEXT NOT NULL,
    last_success TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS sales_iiko_snapshots (
    restaurant_key TEXT NOT NULL REFERENCES restaurants(key),
    sale_date DATE NOT NULL,
    import_id INT UNIQUE REFERENCES sales_imports(id) ON DELETE SET NULL,
    fingerprint TEXT NOT NULL,
    PRIMARY KEY (restaurant_key, sale_date)
);

CREATE TABLE IF NOT EXISTS sales_iiko_verified (
    restaurant_key TEXT PRIMARY KEY REFERENCES restaurants(key),
    mapping_sha256 TEXT NOT NULL,
    reference_day DATE NOT NULL,
    verified_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Distinct from processed_at: a successful reread may not need to rewrite rows.
ALTER TABLE sales_iiko_snapshots ADD COLUMN IF NOT EXISTS observed_at TIMESTAMPTZ;
