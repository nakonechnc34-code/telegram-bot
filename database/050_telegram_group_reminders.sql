CREATE TABLE IF NOT EXISTS telegram_reminder_editors (
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    telegram_id bigint NOT NULL CHECK (telegram_id > 0 AND telegram_id <> owner_id),
    PRIMARY KEY (owner_id, telegram_id)
);

CREATE TABLE IF NOT EXISTS telegram_group_reminders (
    id uuid PRIMARY KEY,
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    chat_id bigint NOT NULL CHECK (chat_id < 0),
    topic_id integer NOT NULL CHECK (topic_id > 1),
    topic_link text NOT NULL CHECK (char_length(topic_link) BETWEEN 1 AND 250),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 80),
    body text NOT NULL CHECK (char_length(body) BETWEEN 1 AND 2500),
    weekdays smallint[] NOT NULL CHECK (cardinality(weekdays) BETWEEN 1 AND 7),
    at_time text NOT NULL CHECK (at_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    enabled_at timestamptz,
    created_by bigint NOT NULL,
    changed_by bigint NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS telegram_group_reminders_owner_idx ON telegram_group_reminders(owner_id);

CREATE TABLE IF NOT EXISTS telegram_reminder_dispatches (
    reminder_id uuid NOT NULL REFERENCES telegram_group_reminders(id),
    scheduled_at timestamptz NOT NULL,
    state text NOT NULL CHECK (state IN ('attempted','sent','unconfirmed','skipped')),
    PRIMARY KEY (reminder_id, scheduled_at)
);
