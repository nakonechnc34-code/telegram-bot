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
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_feed','order_observation_seen','order_observation_second_binding','order_observation_route','order_observation_auto_receipt','order_observation_alert_claim','order_observation_cutover_recovery','order_observation_cutover_claim','order_observation_cutover_quarantine') AND c.relkind='r' AND c.relowner=n.nspowner)<>9
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname='order_observation_deferred_comment')
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- An explicitly unverified current observation stays pending. This is not a
-- delivery receipt and is never updated/deleted by the runtime.
CREATE TABLE wokker_vendor_reviews.order_observation_deferred_comment(
 observation_hash text PRIMARY KEY REFERENCES wokker_vendor_reviews.order_observation_seen(observation_hash) CHECK(observation_hash ~ '^[0-9a-f]{64}$'),
 origin_snapshot_sha256 text NOT NULL REFERENCES wokker_vendor_reviews.order_observation_auto_receipt(snapshot_sha256) CHECK(origin_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 proof_epoch uuid NOT NULL,
 source_first_seen timestamptz NOT NULL,
 route_sha256 text NOT NULL CHECK(route_sha256 ~ '^[0-9a-f]{64}$'),
 binding_revision uuid NOT NULL,
 proof_sha256 text NOT NULL CHECK(proof_sha256 ~ '^[0-9a-f]{64}$'),
 proof_state text NOT NULL CHECK(proof_state IN ('unverified','visible','absent')),
 reason text NOT NULL CHECK(reason IN ('layout_unverified','comment_changed','scan_budget','proof_budget','lease_margin')),
 checked_at timestamptz NOT NULL,
 deferred_at timestamptz NOT NULL,
 CHECK(source_first_seen<=checked_at AND checked_at<=deferred_at),
 CHECK((proof_state='unverified')=(reason<>'lease_margin'))
);
ALTER TABLE wokker_vendor_reviews.order_observation_deferred_comment ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_deferred_comment FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_deferred_comment FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_deferred_comment TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_deferred_comment TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
),
 proof_state text NOT NULL CHECK(proof_state IN ('unverified','visible','absent')),
 reason text NOT NULL CHECK(reason IN ('layout_unverified','comment_changed','scan_budget','lease_margin')),
 checked_at timestamptz NOT NULL,
 deferred_at timestamptz NOT NULL,
 CHECK(source_first_seen<=checked_at AND checked_at<=deferred_at)
);
ALTER TABLE wokker_vendor_reviews.order_observation_deferred_comment ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_deferred_comment FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_deferred_comment FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_deferred_comment TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_deferred_comment TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
