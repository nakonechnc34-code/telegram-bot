-- Private journal: deliberately not served by the legacy administration audit API.
CREATE TABLE IF NOT EXISTS mobile_medbook_audit (
    id BIGSERIAL PRIMARY KEY,
    actor_user_id BIGINT NOT NULL,
    target_user_id BIGINT NOT NULL,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
