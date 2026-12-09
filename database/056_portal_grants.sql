-- Foundation for action-scoped portal grants. Existing modules do not consume
-- these rows until an explicit route integration has been verified.
CREATE TABLE IF NOT EXISTS portal_position_grants (
    position_id integer PRIMARY KEY REFERENCES positions(id) ON DELETE CASCADE,
    permissions jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(permissions) = 'object'),
    revision integer NOT NULL CHECK (revision > 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS portal_person_grants (
    user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    permissions jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(permissions) = 'object'),
    revision integer NOT NULL CHECK (revision > 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS portal_grants_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subject_kind text NOT NULL CHECK (subject_kind IN ('position','person')),
    subject_id bigint NOT NULL,
    changed_by bigint NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    before_grants jsonb NOT NULL,
    after_grants jsonb NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (subject_kind,subject_id,revision)
);
