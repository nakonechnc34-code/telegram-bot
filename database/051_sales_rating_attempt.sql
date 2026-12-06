ALTER TABLE sales_rating_daily_facts ADD COLUMN IF NOT EXISTS last_attempt_at timestamptz;
