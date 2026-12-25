-- MANUAL OPERATOR ONLY. Existing dedicated roles required, no startup migration.
BEGIN;
DO $guard$ BEGIN
  IF to_regclass('wokker_yandex_ratings.dispatch') IS NULL OR
     NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='wokker_yandex_storage' AND NOT rolsuper AND NOT rolbypassrls) OR
     NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='wokker_yandex_runtime' AND NOT rolsuper AND NOT rolbypassrls)
  THEN RAISE EXCEPTION 'Existing ratings schema and dedicated roles required'; END IF;
END $guard$;
-- BEGIN TABLE: isolated fixture only
CREATE TABLE IF NOT EXISTS wokker_yandex_ratings.correction (
    schedule_id uuid NOT NULL,
    report_date date NOT NULL,
    scheduled_at timestamptz NOT NULL,
    chat_id bigint NOT NULL CHECK(chat_id<0),
    topic_id integer NOT NULL CHECK(topic_id>1),
    content_hash text NOT NULL CHECK(content_hash ~ '^[0-9a-f]{64}$'),
    revision uuid NOT NULL,
    original_kind text NOT NULL DEFAULT 'ratings' CHECK(original_kind='ratings'),
    state text NOT NULL CHECK(state IN ('attempted','sent','unconfirmed','skipped')),
    receipt bigint CHECK(receipt>0),
    CHECK ((state='sent')=(receipt IS NOT NULL)),
    CHECK (report_date=(scheduled_at AT TIME ZONE 'Europe/Moscow')::date),
    PRIMARY KEY(schedule_id,report_date,scheduled_at,chat_id,topic_id,content_hash),
    UNIQUE(chat_id,topic_id,scheduled_at,content_hash),
    FOREIGN KEY(schedule_id,report_date,scheduled_at,original_kind)
       REFERENCES wokker_yandex_ratings.dispatch(schedule_id,report_date,scheduled_at,kind) ON DELETE RESTRICT
);
-- END TABLE
ALTER TABLE wokker_yandex_ratings.correction OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_yandex_ratings.correction ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.correction FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_ratings.correction FROM PUBLIC;
REVOKE ALL ON TABLE wokker_yandex_ratings.correction FROM wokker_yandex_runtime;
DROP POLICY IF EXISTS scoped_runtime ON wokker_yandex_ratings.correction;
CREATE POLICY scoped_runtime ON wokker_yandex_ratings.correction TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT, INSERT ON TABLE wokker_yandex_ratings.correction TO wokker_yandex_runtime;
GRANT UPDATE(state,receipt) ON TABLE wokker_yandex_ratings.correction TO wokker_yandex_runtime;
COMMIT;
