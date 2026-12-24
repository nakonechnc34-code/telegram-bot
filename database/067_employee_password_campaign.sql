-- Install only after database/065 and role / backup verification. No account data changes.
BEGIN;
CREATE TABLE IF NOT EXISTS wokker_employee_password_campaign (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS wokker_employee_password_campaign_members (
    user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    completed_at timestamptz
);
ALTER TABLE wokker_employee_password_campaign ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_employee_password_campaign_members ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_employee_password_campaign FROM PUBLIC;
REVOKE ALL ON wokker_employee_password_campaign_members FROM PUBLIC;
COMMIT;
