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
   OR (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_feed','order_observation_seen','order_observation_second_binding','order_observation_route') AND c.relkind='r' AND c.relowner=n.nspowner)<>4
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_auto_receipt'))
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- Immutable wire receipt; existing order-observation feed/queue unchanged.
CREATE TABLE wokker_vendor_reviews.order_observation_auto_receipt(
 snapshot_sha256 text PRIMARY KEY CHECK(snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 generation uuid NOT NULL,
 binding_revision uuid NOT NULL,
 mapping_revision uuid NOT NULL,
 display_day date NOT NULL,
 observed_at timestamptz NOT NULL,
 route_sha256 text NOT NULL CHECK(route_sha256 ~ '^[0-9a-f]{64}$'),
 kind text NOT NULL CHECK(kind IN ('current','rollover')),
 queued integer NOT NULL CHECK(queued BETWEEN 0 AND 199),
 prepared_at timestamptz NOT NULL,
 state text NOT NULL CHECK(state IN ('prepared','acknowledged','superseded_unconfirmed')),
 acknowledged_at timestamptz,
 CHECK((state='acknowledged')=(acknowledged_at IS NOT NULL)),
 CHECK(acknowledged_at IS NULL OR acknowledged_at>=prepared_at),
 UNIQUE (generation,binding_revision,mapping_revision,observed_at)
);
ALTER TABLE wokker_vendor_reviews.order_observation_auto_receipt ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_auto_receipt FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_auto_receipt FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_auto_receipt TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_auto_receipt TO wokker_yandex_runtime;
GRANT UPDATE(state,acknowledged_at) ON TABLE wokker_vendor_reviews.order_observation_auto_receipt TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
