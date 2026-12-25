-- MANUAL OPERATOR ONLY. Existing dedicated roles/guarded PG17 schema required.
-- Release the new DB witness with correction feature OFF before this migration.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
DO $guard$ BEGIN
 IF current_database()<>'postgres' OR session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcreaterole AND rolbypassrls AND NOT rolsuper)
 THEN RAISE EXCEPTION 'Ratings correction: wrong operator or database'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
   WHERE n.nspname='wokker_yandex_ratings' AND r.rolname='wokker_yandex_storage' AND NOT r.rolcanlogin AND NOT r.rolsuper)
   OR NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_yandex_ratings' AND c.relname='dispatch' AND c.relkind='r' AND c.relowner=n.nspowner)
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_yandex_ratings' AND c.relname='correction')
 THEN RAISE EXCEPTION 'Ratings correction: unexpected schema'; END IF;
END $guard$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- BEGIN TABLE: isolated fixture only
CREATE TABLE wokker_yandex_ratings.correction (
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
-- BEGIN POLICY: isolated fixture only
ALTER TABLE wokker_yandex_ratings.correction ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.correction FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_ratings.correction FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_ratings.correction TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT, INSERT ON TABLE wokker_yandex_ratings.correction TO wokker_yandex_runtime;
GRANT UPDATE(state,receipt) ON TABLE wokker_yandex_ratings.correction TO wokker_yandex_runtime;
-- END POLICY
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
