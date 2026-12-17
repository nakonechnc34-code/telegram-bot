-- Optional manual Android v9 QA only. Apply explicitly; no automatic migration.
BEGIN;
CREATE TABLE wokker_android_manual_news_pilot (
    id bigint GENERATED ALWAYS AS IDENTITY (START WITH 9000000000000000000) PRIMARY KEY,
    user_id bigint NOT NULL,
    session_key text REFERENCES web_sessions(token) ON DELETE SET NULL,
    token_digest char(64) NOT NULL,
    news_id bigint NOT NULL CHECK (news_id>0),
    title_sha256 char(64) NOT NULL CHECK (title_sha256 ~ '^[a-f0-9]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    UNIQUE(user_id,news_id)
);
COMMIT;
