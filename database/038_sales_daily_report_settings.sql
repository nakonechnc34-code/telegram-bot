-- Адреса для будущей сетевой рассылки Sales. Сама рассылка не запускается.
CREATE TABLE IF NOT EXISTS sales_daily_report_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    recipients TEXT[] NOT NULL CHECK (cardinality(recipients) <= 20),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
