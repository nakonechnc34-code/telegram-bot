-- Manual operator installation only, after verifying backup/restore and constrained runtime role.
BEGIN;
CREATE SCHEMA IF NOT EXISTS wokker_yandex_ratings;
REVOKE ALL ON SCHEMA wokker_yandex_ratings FROM PUBLIC;
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.binding (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    revision uuid NOT NULL UNIQUE,
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    chat_id bigint NOT NULL CHECK (chat_id < 0),
    topic_id integer NOT NULL CHECK (topic_id > 1),
    topic_link text NOT NULL CHECK (char_length(topic_link)<=250),
    daily_time text NOT NULL CHECK (daily_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    mapping jsonb NOT NULL CHECK (jsonb_typeof(mapping)='object'),
    test_state text NOT NULL CHECK (test_state IN ('untested','attempted','sent','unconfirmed')),
    enabled_at timestamptz
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.snapshot (
    source text PRIMARY KEY CHECK (source IN ('vendor','maps')),
    revision uuid NOT NULL,
    observed_at timestamptz NOT NULL,
    ratings jsonb NOT NULL CHECK (jsonb_typeof(ratings)='object')
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.dispatch (
    report_date date PRIMARY KEY,
    revision uuid NOT NULL,
    scheduled_at timestamptz NOT NULL,
    state text NOT NULL CHECK (state IN ('attempted','sent','unconfirmed','skipped')),
    receipt bigint CHECK (receipt>0),
    CHECK ((state='sent')=(receipt IS NOT NULL))
);
ALTER TABLE wokker_yandex_ratings.binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.dispatch ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_yandex_ratings FROM PUBLIC;
COMMIT;
