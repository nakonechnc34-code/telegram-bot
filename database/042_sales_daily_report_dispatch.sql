-- A durable, network-wide daily claim. No recipient addresses or content in the ledger.
CREATE TABLE IF NOT EXISTS sales_daily_report_dispatch (
    report_date DATE PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('sending', 'sent', 'partial', 'failed', 'unconfirmed')),
    accepted_count INTEGER NOT NULL DEFAULT 0 CHECK (accepted_count >= 0),
    recipient_count INTEGER NOT NULL CHECK (recipient_count BETWEEN 1 AND 20),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
