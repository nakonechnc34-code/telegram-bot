CREATE TABLE IF NOT EXISTS sales_telegram_schedules (
    territory_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    chat_id bigint NOT NULL CHECK (chat_id < 0),
    topic_id integer NOT NULL CHECK (topic_id > 1),
    chat_title text NOT NULL,
    topic_link text NOT NULL,
    slots text[] NOT NULL CHECK (cardinality(slots) BETWEEN 1 AND 12),
    enabled boolean NOT NULL DEFAULT false,
    revision uuid NOT NULL,
    test_state text NOT NULL DEFAULT 'pending' CHECK (test_state IN ('pending','attempted','sent')),
    enabled_at timestamptz,
    changed_by bigint NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (chat_id, topic_id)
);

CREATE TABLE IF NOT EXISTS sales_telegram_dispatches (
    chat_id bigint NOT NULL,
    topic_id integer NOT NULL,
    scheduled_at timestamptz NOT NULL,
    territory_id bigint NOT NULL,
    state text NOT NULL CHECK (state IN ('attempted','sent','unconfirmed','skipped')),
    PRIMARY KEY (chat_id, topic_id, scheduled_at),
    UNIQUE (territory_id, scheduled_at)
);
