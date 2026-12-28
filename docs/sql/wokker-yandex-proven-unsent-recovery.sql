-- Operator-only, explicit approved rollout. Never startup DDL.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
DO $recovery_guard$
BEGIN
 IF current_database()<>'postgres' OR session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcreaterole AND rolbypassrls AND NOT rolsuper)
 THEN RAISE EXCEPTION 'Proven unsent recovery: wrong operator or database'; END IF;
 IF (SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres')<>1
 OR NOT EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member JOIN pg_roles g ON g.oid=m.grantor
       WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres' AND g.rolname='supabase_admin'
        AND m.admin_option AND NOT m.inherit_option AND NOT m.set_option)
 THEN RAISE EXCEPTION 'Proven unsent recovery: unexpected existing operator membership'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
   WHERE n.nspname='wokker_yandex_ratings' AND r.rolname='wokker_yandex_storage' AND NOT r.rolcanlogin AND NOT r.rolsuper)
   OR NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_yandex_ratings' AND c.relname='dispatch' AND c.relkind='r' AND c.relowner=n.nspowner)
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_yandex_ratings' AND c.relname='proven_unsent_recovery')
 THEN RAISE EXCEPTION 'Proven unsent recovery: unexpected schema'; END IF;
END $recovery_guard$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT FALSE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
CREATE TABLE wokker_yandex_ratings.proven_unsent_recovery (
 schedule_id uuid NOT NULL,
 report_date date NOT NULL,
 scheduled_at timestamptz NOT NULL,
 kind text NOT NULL CHECK(kind IN ('overview','ratings')),
 revision uuid NOT NULL,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 chat_id bigint NOT NULL CHECK(chat_id<0),
 topic_id integer NOT NULL CHECK(topic_id>1),
 evidence_hash text NOT NULL UNIQUE CHECK(evidence_hash ~ '^[0-9a-f]{64}$'),
 approval_hash text NOT NULL UNIQUE CHECK(approval_hash ~ '^[0-9a-f]{64}$'),
 png_hash text NOT NULL CHECK(png_hash ~ '^[0-9a-f]{64}$'),
 observed_at timestamptz NOT NULL,
 claimed_at timestamptz NOT NULL,
 state text NOT NULL CHECK(state IN ('attempted','unconfirmed','sent')),
 receipt bigint CHECK(receipt>0),
 CHECK ((state='sent')=(receipt IS NOT NULL)),
 CHECK (observed_at<=claimed_at AND scheduled_at<=claimed_at),
 CHECK (report_date=(scheduled_at AT TIME ZONE 'Europe/Moscow')::date
   AND report_date=(observed_at AT TIME ZONE 'Europe/Moscow')::date
   AND report_date=(claimed_at AT TIME ZONE 'Europe/Moscow')::date),
 PRIMARY KEY(schedule_id,report_date,scheduled_at,kind),
 UNIQUE(chat_id,topic_id,scheduled_at,kind),
 UNIQUE(chat_id,receipt),
 FOREIGN KEY(schedule_id,report_date,scheduled_at,kind)
   REFERENCES wokker_yandex_ratings.dispatch(schedule_id,report_date,scheduled_at,kind) ON DELETE RESTRICT
);
ALTER TABLE wokker_yandex_ratings.proven_unsent_recovery ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_ratings.proven_unsent_recovery FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_yandex_ratings.proven_unsent_recovery FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_yandex_ratings.proven_unsent_recovery TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_yandex_ratings.proven_unsent_recovery TO wokker_yandex_runtime;
GRANT UPDATE(state,receipt) ON TABLE wokker_yandex_ratings.proven_unsent_recovery TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
DO $recovery_guard$
BEGIN
 IF (SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres')<>1
 OR NOT EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member JOIN pg_roles g ON g.oid=m.grantor
       WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres' AND g.rolname='supabase_admin'
        AND m.admin_option AND NOT m.inherit_option AND NOT m.set_option)
 THEN RAISE EXCEPTION 'Proven unsent recovery: operator membership was not preserved'; END IF;
END $recovery_guard$;
COMMIT;
