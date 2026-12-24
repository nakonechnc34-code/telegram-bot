-- Fresh isolated manual operator schema for multi-schedule ratings.
-- Do not apply over the superseded singleton prototype; no automatic migration.
BEGIN;
CREATE SCHEMA IF NOT EXISTS wokker_yandex_ratings;
REVOKE ALL ON SCHEMA wokker_yandex_ratings FROM PUBLIC;
DO $wokker_guard$ BEGIN
    IF to_regclass('wokker_yandex_ratings.binding') IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM information_schema.columns WHERE table_schema='wokker_yandex_ratings' AND table_name='binding' AND column_name='schedule_id'
    ) THEN RAISE EXCEPTION 'Superseded singleton schema detected; operator migration required'; END IF;
END $wokker_guard$;
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    revision uuid NOT NULL UNIQUE,
    mapping jsonb NOT NULL CHECK (jsonb_typeof(mapping)='object')
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.binding (
    schedule_id uuid PRIMARY KEY,
    revision uuid NOT NULL UNIQUE,
    owner_id bigint NOT NULL CHECK (owner_id > 0),
    territory_id bigint CHECK (territory_id > 0),
    chat_id bigint NOT NULL CHECK (chat_id < 0),
    topic_id integer NOT NULL CHECK (topic_id > 1),
    topic_link text NOT NULL CHECK (char_length(topic_link)<=250),
    daily_time text NOT NULL CHECK (daily_time ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    weekdays integer[] NOT NULL CHECK (cardinality(weekdays) BETWEEN 1 AND 7 AND weekdays <@ ARRAY[0,1,2,3,4,5,6] AND array_position(weekdays,NULL) IS NULL),
    overview_periods jsonb NOT NULL CHECK (jsonb_typeof(overview_periods)='object'),
    include_overview boolean NOT NULL DEFAULT false,
    test_state text NOT NULL CHECK (test_state IN ('untested','attempted','sent','unconfirmed')),
    enabled_at timestamptz,
    UNIQUE (chat_id,topic_id,daily_time)
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.snapshot (
    source text NOT NULL CHECK (source IN ('vendor','maps')),
    report_date date NOT NULL,
    revision uuid NOT NULL,
    observed_at timestamptz NOT NULL,
    ratings jsonb NOT NULL CHECK (jsonb_typeof(ratings)='object'),
    PRIMARY KEY (source,report_date),
    CHECK (report_date=(observed_at AT TIME ZONE 'Europe/Moscow')::date)
);
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.dispatch (
    schedule_id uuid NOT NULL REFERENCES wokker_yandex_ratings.binding(schedule_id) ON DELETE RESTRICT,
    report_date date NOT NULL,
    revision uuid NOT NULL,
    scheduled_at timestamptz NOT NULL,
    chat_id bigint NOT NULL CHECK (chat_id<0),
    topic_id integer NOT NULL CHECK(topic_id>1),
    kind text NOT NULL CHECK(kind IN ('ratings','overview')),
    period_from date,
    period_through date,
    CHECK ((kind='ratings' AND period_from IS NULL AND period_through IS NULL) OR
        (kind='overview' AND period_from IS NOT NULL AND period_through IS NOT NULL AND period_from<=period_through AND
        period_from>=report_date-7 AND period_through<report_date)),
    state text NOT NULL CHECK (state IN ('attempted','sent','unconfirmed','skipped')),
    receipt bigint CHECK (receipt>0),
    CHECK ((state='sent')=(receipt IS NOT NULL)),
    CHECK (report_date=(scheduled_at AT TIME ZONE 'Europe/Moscow')::date),
    PRIMARY KEY(schedule_id,report_date,scheduled_at,kind),
    UNIQUE(chat_id,topic_id,scheduled_at,kind)
);
ALTER TABLE wokker_yandex_ratings.settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.snapshot ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.dispatch ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_yandex_ratings FROM PUBLIC;
COMMIT;
