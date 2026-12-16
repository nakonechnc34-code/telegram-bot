-- Operator-applied migration for an approved isolated notification pilot.
-- NOT auto-run by application init or deployments.
BEGIN;
CREATE TABLE IF NOT EXISTS wokker_native_push_devices (
    session_key TEXT PRIMARY KEY REFERENCES web_sessions(token) ON DELETE CASCADE,
    token_digest CHAR(64) UNIQUE NOT NULL,
    provider_token TEXT NOT NULL CHECK (length(provider_token) BETWEEN 20 AND 4096),
    work_consent BOOLEAN NOT NULL DEFAULT FALSE,
    installed INTEGER NOT NULL CHECK (installed BETWEEN 1 AND 2100000000),
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS wokker_native_push_receipts (
    token_digest CHAR(64) PRIMARY KEY,
    last_version INTEGER NOT NULL CHECK (last_version BETWEEN 1 AND 2100000000)
);
COMMIT;
