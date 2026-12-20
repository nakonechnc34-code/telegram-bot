-- Enrollment only. Not an automatic migration; no sender or delivery grants.
BEGIN;
CREATE SCHEMA wokker_ios_news;
REVOKE ALL ON SCHEMA wokker_ios_news FROM PUBLIC;
CREATE TABLE wokker_ios_news.subscriptions (
    session_key text PRIMARY KEY REFERENCES public.web_sessions(token) ON DELETE CASCADE,
    endpoint text NOT NULL UNIQUE CHECK (octet_length(endpoint) BETWEEN 1 AND 2048),
    p256dh text NOT NULL CHECK (p256dh ~ '^[A-Za-z0-9_-]{87}$'),
    auth text NOT NULL CHECK (auth ~ '^[A-Za-z0-9_-]{22}$'),
    consented_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE wokker_ios_news.subscriptions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_ios_news.subscriptions FROM PUBLIC;
COMMIT;
