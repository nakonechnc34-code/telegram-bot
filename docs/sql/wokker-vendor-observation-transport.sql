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
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_feed','order_observation_seen'))
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
CREATE TABLE wokker_vendor_reviews.order_observation_feed(
 singleton boolean PRIMARY KEY CHECK(singleton),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 generation uuid NOT NULL,
 binding_revision uuid NOT NULL,
 mapping_revision uuid NOT NULL,
 scope text NOT NULL CHECK(scope ~ '^[0-9a-f]{64}$'),
 display_day date NOT NULL,
 observed_at timestamptz NOT NULL
);
CREATE TABLE wokker_vendor_reviews.order_observation_seen(
 observation_hash text PRIMARY KEY CHECK(observation_hash ~ '^[0-9a-f]{64}$'),
 restaurant_key text NOT NULL CHECK(length(restaurant_key) BETWEEN 1 AND 100),
 display_day date NOT NULL,
 rating integer NOT NULL CHECK(rating BETWEEN 1 AND 5),
 first_seen timestamptz NOT NULL,
 visible boolean NOT NULL,
 state text NOT NULL CHECK(state IN ('baseline','pending','attempted','sent','unconfirmed','suppressed')),
 order_number text CHECK(order_number ~ '^[0-9]{6}-[0-9]{7}$'),
 receipt bigint CHECK(receipt>0),
 CHECK((state='pending')=(order_number IS NOT NULL)),
 CHECK((state='sent')=(receipt IS NOT NULL))
);
CREATE INDEX order_observation_pending ON wokker_vendor_reviews.order_observation_seen(first_seen,observation_hash) WHERE state='pending' AND visible;
CREATE INDEX order_observation_visible ON wokker_vendor_reviews.order_observation_seen(observation_hash) WHERE visible;
ALTER TABLE wokker_vendor_reviews.order_observation_feed ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_feed FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_seen ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_seen FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_feed,wokker_vendor_reviews.order_observation_seen FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_feed TO wokker_yandex_runtime USING(true) WITH CHECK(true);
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_seen TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE ON TABLE wokker_vendor_reviews.order_observation_feed,wokker_vendor_reviews.order_observation_seen TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
