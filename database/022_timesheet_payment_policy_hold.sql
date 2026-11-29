CREATE TABLE IF NOT EXISTS timesheet_payment_policy_holds (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    paused BOOLEAN NOT NULL,
    actor_id BIGINT NOT NULL,
    reason TEXT NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 1000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
