-- Sales only: explicit daily revenue targets; absent plan differs from zero.
CREATE TABLE IF NOT EXISTS sales_daily_plans (
    restaurant_key TEXT NOT NULL REFERENCES restaurants(key) ON DELETE CASCADE,
    plan_date DATE NOT NULL,
    amount NUMERIC(14,2) NOT NULL CHECK (amount >= 0),
    updated_by BIGINT NOT NULL REFERENCES users(user_id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (restaurant_key, plan_date)
);
CREATE INDEX IF NOT EXISTS idx_sales_daily_plans_date ON sales_daily_plans(plan_date);
