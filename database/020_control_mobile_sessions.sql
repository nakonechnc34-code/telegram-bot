-- Existing sessions retain desktop compatibility. New mobile sessions are restricted server-side.
ALTER TABLE control_sessions ADD COLUMN IF NOT EXISTS client_kind TEXT NOT NULL DEFAULT 'desktop'
    CHECK (client_kind IN ('desktop','mobile'));
