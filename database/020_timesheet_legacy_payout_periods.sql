CREATE TABLE IF NOT EXISTS timesheet_legacy_payout_periods (
    payment_id INTEGER PRIMARY KEY REFERENCES payments(id),
    restaurant_key TEXT NOT NULL,
    month_start DATE NOT NULL CHECK (EXTRACT(DAY FROM month_start) = 1),
    revision INTEGER NOT NULL,
    user_id BIGINT NOT NULL,
    amount NUMERIC(18,2) NOT NULL CHECK (amount > 0),
    created_by BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason TEXT NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 1000),
    FOREIGN KEY (restaurant_key, month_start, revision, user_id)
        REFERENCES timesheet_accrual_snapshots (restaurant_key, month_start, revision, user_id)
);

CREATE INDEX IF NOT EXISTS idx_timesheet_legacy_payout_account
    ON timesheet_legacy_payout_periods (restaurant_key, month_start, user_id);
