-- Install before enabling the opt-in flag. Does not touch any existing account.
BEGIN;
CREATE TABLE IF NOT EXISTS wokker_employee_first_login (
    user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    login text NOT NULL,
    temporary_hash text NOT NULL,
    expires_at timestamptz NOT NULL
);
ALTER TABLE wokker_employee_first_login ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_employee_first_login FROM PUBLIC;
COMMIT;
