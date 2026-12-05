CREATE TABLE IF NOT EXISTS sales_rating_daily_facts (
    restaurant_key text NOT NULL REFERENCES restaurants(key) ON DELETE CASCADE,
    sale_date date NOT NULL,
    fingerprint text NOT NULL,
    quantities jsonb NOT NULL,
    checked_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (restaurant_key, sale_date)
);
CREATE TABLE IF NOT EXISTS sales_rating_worker_lease (
    id smallint PRIMARY KEY CHECK (id = 1),
    next_attempt timestamptz NOT NULL,
    attempt_id uuid NOT NULL
);
