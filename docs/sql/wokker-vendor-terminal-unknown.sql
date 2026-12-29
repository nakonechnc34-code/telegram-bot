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
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_feed','order_observation_seen','order_observation_second_binding','order_observation_route','order_observation_auto_receipt','order_observation_alert_claim','order_observation_cutover_recovery','order_observation_cutover_claim','order_observation_cutover_quarantine','order_observation_deferred_comment','order_observation_alert_quarantine','order_observation_attempt_hold') AND c.relkind='r' AND c.relowner=n.nspowner)<>12
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname='order_observation_terminal_unknown')
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- Immutable terminal runtime disposition; NOT owner approval, sent or suppressed.
CREATE TABLE wokker_vendor_reviews.order_observation_terminal_unknown(
 observation_hash text PRIMARY KEY REFERENCES wokker_vendor_reviews.order_observation_alert_claim(observation_hash) CHECK(observation_hash ~ '^[0-9a-f]{64}$'),
 snapshot_sha256 text NOT NULL REFERENCES wokker_vendor_reviews.order_observation_auto_receipt(snapshot_sha256),
 proof_epoch uuid NOT NULL,
 proof_sha256 text NOT NULL CHECK(proof_sha256 ~ '^[0-9a-f]{64}$'),
 route_sha256 text NOT NULL CHECK(route_sha256 ~ '^[0-9a-f]{64}$'),
 binding_revision uuid NOT NULL,
 claimed_at timestamptz NOT NULL,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 authorized_at timestamptz NOT NULL CHECK(authorized_at>=claimed_at),
 decision_digest text NOT NULL CHECK(decision_digest ~ '^[0-9a-f]{64}$')
);
ALTER TABLE wokker_vendor_reviews.order_observation_terminal_unknown ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_terminal_unknown FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_terminal_unknown FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_terminal_unknown TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_terminal_unknown TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
