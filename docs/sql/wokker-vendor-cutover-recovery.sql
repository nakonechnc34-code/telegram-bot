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
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_feed','order_observation_seen','order_observation_second_binding','order_observation_route','order_observation_auto_receipt','order_observation_alert_claim') AND c.relkind='r' AND c.relowner=n.nspowner)<>6
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_cutover_recovery','order_observation_cutover_claim'))
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- Separate one-time recovery authorization and immutable at-most-once claim.
CREATE TABLE wokker_vendor_reviews.order_observation_cutover_recovery(
 receipt_id uuid PRIMARY KEY,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 generation uuid NOT NULL,
 binding_revision uuid NOT NULL,
 mapping_revision uuid NOT NULL,
 second_revision uuid NOT NULL,
 feed_observed_at timestamptz NOT NULL,
 activation_at timestamptz NOT NULL,
 route_sha256 text NOT NULL CHECK(route_sha256 ~ '^[0-9a-f]{64}$'),
 manifest_sha256 text NOT NULL CHECK(manifest_sha256 ~ '^[0-9a-f]{64}$'),
 epoch uuid NOT NULL,
 authorized_at timestamptz NOT NULL,
 until timestamptz NOT NULL,
 pending_count integer NOT NULL CHECK(pending_count BETWEEN 1 AND 199),
 send_started_at timestamptz,
 send_digest text CHECK(send_digest ~ '^[0-9a-f]{64}$'),
 send_snapshot_sha256 text CHECK(send_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 send_proof_sha256 text CHECK(send_proof_sha256 ~ '^[0-9a-f]{64}$'),
 CHECK(feed_observed_at<=activation_at AND activation_at<=authorized_at),
 CHECK(until>authorized_at AND until-authorized_at<=interval '30 minutes'),
 CHECK((send_started_at IS NULL)=(send_digest IS NULL) AND (send_started_at IS NULL)=(send_snapshot_sha256 IS NULL)
       AND (send_started_at IS NULL)=(send_proof_sha256 IS NULL)),
 CHECK(send_started_at IS NULL OR (send_started_at>=authorized_at AND send_started_at<until))
);
CREATE TABLE wokker_vendor_reviews.order_observation_cutover_claim(
 observation_hash text PRIMARY KEY REFERENCES wokker_vendor_reviews.order_observation_seen(observation_hash) CHECK(observation_hash ~ '^[0-9a-f]{64}$'),
 receipt_id uuid NOT NULL REFERENCES wokker_vendor_reviews.order_observation_cutover_recovery(receipt_id),
 proof_sha256 text NOT NULL CHECK(proof_sha256 ~ '^[0-9a-f]{64}$'),
 proof_state text NOT NULL CHECK(proof_state IN ('visible','absent')),
 verified_at timestamptz NOT NULL,
 binding_revision uuid NOT NULL,
 claimed_at timestamptz NOT NULL,
 CHECK(verified_at<=claimed_at)
);
ALTER TABLE wokker_vendor_reviews.order_observation_cutover_recovery ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_cutover_recovery FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_cutover_claim ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_cutover_claim FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_cutover_recovery,wokker_vendor_reviews.order_observation_cutover_claim FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_cutover_recovery TO wokker_yandex_runtime USING(true) WITH CHECK(true);
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_cutover_claim TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_cutover_recovery,wokker_vendor_reviews.order_observation_cutover_claim TO wokker_yandex_runtime;
GRANT UPDATE(send_started_at,send_digest,send_snapshot_sha256,send_proof_sha256) ON TABLE wokker_vendor_reviews.order_observation_cutover_recovery TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
