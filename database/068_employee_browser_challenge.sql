-- Operator-only additive migration. Install after 065/067 and verified backup/role.
BEGIN;
CREATE TABLE IF NOT EXISTS wokker_employee_browser_challenge (
    user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    token_digest text NOT NULL UNIQUE CHECK (length(token_digest)=64),
    state_digest text NOT NULL CHECK (length(state_digest)=64),
    expires_at timestamptz NOT NULL
);
ALTER TABLE wokker_employee_browser_challenge ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_employee_browser_challenge FROM PUBLIC;
COMMIT;
