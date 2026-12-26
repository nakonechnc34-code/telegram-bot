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
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_second_binding','order_observation_route'))
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- Additive: old singleton binding, feed and rows are untouched.
CREATE TABLE wokker_vendor_reviews.order_observation_second_binding(
 singleton boolean PRIMARY KEY CHECK(singleton),
 revision uuid NOT NULL UNIQUE,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 primary_revision uuid NOT NULL,
 primary_territory_id bigint NOT NULL CHECK(primary_territory_id>0),
 primary_point_keys text[] NOT NULL CHECK(cardinality(primary_point_keys) BETWEEN 1 AND 200),
 territory_id bigint NOT NULL CHECK(territory_id>0),
 point_keys text[] NOT NULL CHECK(cardinality(point_keys) BETWEEN 1 AND 200),
 chat_id bigint NOT NULL CHECK(chat_id<0),
 topic_id integer NOT NULL CHECK(topic_id>1),
 topic_link text NOT NULL CHECK(length(topic_link)<=250),
 complaint_enabled boolean NOT NULL,
 neutral_enabled boolean NOT NULL,
 praise_enabled boolean NOT NULL,
 CHECK(complaint_enabled OR neutral_enabled OR praise_enabled),
 test_state text NOT NULL CHECK(test_state IN ('untested','attempted','sent','unconfirmed')),
 test_receipt bigint CHECK(test_receipt>0),
 CHECK((test_state='sent')=(test_receipt IS NOT NULL)),
 activated_at timestamptz,
 baseline_observed_at timestamptz,
 CHECK((activated_at IS NULL)=(baseline_observed_at IS NULL)),
 CHECK(activated_at IS NULL OR test_state='sent')
);
CREATE TABLE wokker_vendor_reviews.order_observation_route(
 observation_hash text PRIMARY KEY REFERENCES wokker_vendor_reviews.order_observation_seen(observation_hash),
 binding_revision uuid NOT NULL,
 territory_id bigint NOT NULL CHECK(territory_id>0),
 chat_id bigint NOT NULL CHECK(chat_id<0),
 topic_id integer NOT NULL CHECK(topic_id>1)
);
ALTER TABLE wokker_vendor_reviews.order_observation_second_binding ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_second_binding FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_route ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_route FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_second_binding,wokker_vendor_reviews.order_observation_route FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_second_binding TO wokker_yandex_runtime USING(true) WITH CHECK(true);
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_route TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT,UPDATE ON TABLE wokker_vendor_reviews.order_observation_second_binding TO wokker_yandex_runtime;
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_route TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
