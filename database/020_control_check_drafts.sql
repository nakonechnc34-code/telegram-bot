CREATE TABLE IF NOT EXISTS control_check_drafts (
 check_id BIGINT NOT NULL REFERENCES control_checks(id) ON DELETE CASCADE,
 user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
 answers JSONB NOT NULL DEFAULT '{}'::jsonb,
 revision BIGINT NOT NULL DEFAULT 1 CHECK (revision > 0),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 PRIMARY KEY (check_id,user_id)
);
