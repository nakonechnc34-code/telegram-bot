-- CONTROL 5.2: preserve originals, never physically remove completed reports.
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS report_state TEXT NOT NULL DEFAULT 'active' CHECK(report_state IN ('active','void','trash','rework'));
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS report_revision BIGINT NOT NULL DEFAULT 0 CHECK(report_revision >= 0);
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS rework_by BIGINT REFERENCES users(user_id);
ALTER TABLE control_checks ADD COLUMN IF NOT EXISTS original_completed_at TIMESTAMPTZ;
ALTER TABLE control_tasks ADD COLUMN IF NOT EXISTS report_active BOOLEAN NOT NULL DEFAULT TRUE;
CREATE UNIQUE INDEX IF NOT EXISTS control_tasks_active_question_uidx ON control_tasks(check_id,question_key) WHERE report_active;
ALTER TABLE control_tasks DROP CONSTRAINT IF EXISTS control_tasks_check_id_question_key_key;
CREATE TABLE IF NOT EXISTS control_report_versions (
    id BIGSERIAL PRIMARY KEY,
    check_id BIGINT NOT NULL REFERENCES control_checks(id),
    revision BIGINT NOT NULL,
    actor_id BIGINT NOT NULL REFERENCES users(user_id),
    action TEXT NOT NULL CHECK(action IN ('edit','void','trash','restore','rework','resubmit')),
    reason TEXT NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 4000),
    before_state TEXT NOT NULL,
    after_state TEXT NOT NULL,
    before_answers JSONB NOT NULL,
    after_answers JSONB NOT NULL,
    before_score NUMERIC(5,2),
    after_score NUMERIC(5,2),
    before_completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(check_id,revision)
);
CREATE TABLE IF NOT EXISTS control_report_version_photos (
    version_id BIGINT NOT NULL REFERENCES control_report_versions(id),
    photo_id BIGINT NOT NULL,
    question_key TEXT NOT NULL,
    gallery_slot SMALLINT NOT NULL,
    uploaded_by BIGINT NOT NULL REFERENCES users(user_id),
    content_type TEXT NOT NULL,
    content BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY(version_id,photo_id)
);
CREATE INDEX IF NOT EXISTS control_checks_report_state_idx ON control_checks(report_state,completed_at);
