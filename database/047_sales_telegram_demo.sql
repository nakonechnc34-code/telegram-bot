CREATE TABLE IF NOT EXISTS sales_telegram_demo_attempts (
    user_id BIGINT PRIMARY KEY,
    nonce TEXT NOT NULL,
    issued_epoch BIGINT NOT NULL,
    attempted BOOLEAN NOT NULL DEFAULT FALSE
);
