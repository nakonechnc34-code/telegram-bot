-- Add only the independent order-observation tables. No data restoration,
-- no provider calls, no startup DDL. Requires the existing restricted schema.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
DO $$
BEGIN
 IF current_database()<>'postgres' OR session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcreaterole AND rolbypassrls AND NOT rolsuper)
 THEN RAISE EXCEPTION 'Vendor observation: wrong operator or database'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
   WHERE n.nspname='wokker_vendor_reviews' AND r.rolname='wokker_yandex_storage' AND NOT r.rolcanlogin AND NOT r.rolsuper)
   OR NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname='binding' AND c.relkind='r' AND c.relowner=n.nspowner)
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_health_status','order_observation_health_incident'))
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- Separate opt-in aggregate health monitoring only; no review queue mutation.
CREATE TABLE wokker_vendor_reviews.order_observation_health_status(
 singleton boolean PRIMARY KEY CHECK(singleton),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 binding_revision uuid NOT NULL,
 checked_at timestamptz NOT NULL,
 last_success_at timestamptz,
 state text NOT NULL CHECK(state IN ('healthy','checking','stopped')),
 reason text NOT NULL CHECK(length(reason) BETWEEN 1 AND 64),
 CHECK(last_success_at IS NULL OR last_success_at<=checked_at)
);
CREATE TABLE wokker_vendor_reviews.order_observation_health_incident(
 incident_id uuid PRIMARY KEY,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 binding_revision uuid NOT NULL,
 chat_id bigint NOT NULL CHECK(chat_id<0),
 topic_id integer NOT NULL CHECK(topic_id>1),
 reason text NOT NULL CHECK(length(reason) BETWEEN 1 AND 64),
 opened_at timestamptz NOT NULL,
 closed_at timestamptz,
 state text NOT NULL CHECK(state IN ('attempted','sent','unconfirmed')),
 receipt bigint CHECK(receipt>0),
 CHECK((state='sent')=(receipt IS NOT NULL)),
 CHECK(closed_at IS NULL OR opened_at<=closed_at)
);
CREATE UNIQUE INDEX one_open_vendor_health_incident ON wokker_vendor_reviews.order_observation_health_incident ((true)) WHERE closed_at IS NULL;
ALTER TABLE wokker_vendor_reviews.order_observation_health_status ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_health_status FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_health_incident ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_health_incident FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_health_status,wokker_vendor_reviews.order_observation_health_incident FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_health_status TO wokker_yandex_runtime USING(true) WITH CHECK(true);
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_health_incident TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE ON TABLE wokker_vendor_reviews.order_observation_health_status TO wokker_yandex_runtime;
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_health_incident TO wokker_yandex_runtime;
GRANT UPDATE(state,receipt,closed_at) ON TABLE wokker_vendor_reviews.order_observation_health_incident TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
