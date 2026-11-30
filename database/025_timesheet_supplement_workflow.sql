-- Existing pending/approved/rejected requests retain their amounts and state.
CREATE TABLE IF NOT EXISTS timesheet_supplement_kinds (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 90),
    active BOOLEAN NOT NULL DEFAULT TRUE
);
CREATE UNIQUE INDEX IF NOT EXISTS timesheet_supplement_kinds_name
    ON timesheet_supplement_kinds(lower(btrim(name)));
INSERT INTO timesheet_supplement_kinds(id,name) VALUES
    ('bonus','Премия'),('reward','Дополнительное вознаграждение'),
    ('compensation','Компенсация'),('extra','Доплата'),('other','Прочая выплата')
ON CONFLICT DO NOTHING;
ALTER TABLE timesheet_payment_supplements
    DROP CONSTRAINT IF EXISTS timesheet_payment_supplements_state_check;
ALTER TABLE timesheet_payment_supplements
    ADD CONSTRAINT timesheet_payment_supplements_state_check
    CHECK (state IN ('draft','pending','returned','approved','rejected'));
ALTER TABLE timesheet_payment_supplements ALTER COLUMN state SET DEFAULT 'draft';
ALTER TABLE timesheet_payment_supplements ADD COLUMN IF NOT EXISTS kind_id TEXT REFERENCES timesheet_supplement_kinds(id);
ALTER TABLE timesheet_payment_supplements ADD COLUMN IF NOT EXISTS kind_name TEXT;
ALTER TABLE timesheet_payment_supplements ADD COLUMN IF NOT EXISTS planned_date DATE;
ALTER TABLE timesheet_payment_supplements ADD COLUMN IF NOT EXISTS revision INTEGER NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS timesheet_supplement_events (
    supplement_id BIGINT NOT NULL REFERENCES timesheet_payment_supplements(id),
    revision INTEGER NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('create','edit','submit','returned','approved','rejected')),
    actor_id BIGINT NOT NULL,
    comment TEXT NOT NULL,
    details JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (supplement_id,revision)
);
