-- Shared fixed-window login attempt counters. No passwords or tokens stored.
CREATE TABLE IF NOT EXISTS login_rate_limits (
    scope TEXT NOT NULL CHECK (scope IN ('ip', 'account')),
    subject_hash TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    attempts INTEGER NOT NULL CHECK (attempts > 0),
    PRIMARY KEY (scope, subject_hash)
);
CREATE INDEX IF NOT EXISTS idx_login_rate_limits_window ON login_rate_limits(window_start);
