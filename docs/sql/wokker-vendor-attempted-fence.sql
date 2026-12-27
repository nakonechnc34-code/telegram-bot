-- OFF/stopped release only. Schema-only; no active generation is inserted.
-- Production operator must independently verify the old sender instances
-- terminated before installing/attesting a generation. Never infer it from time.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
DO $$
BEGIN
 IF current_database()<>'postgres' OR session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcreaterole AND rolbypassrls AND NOT rolsuper)
 THEN RAISE EXCEPTION 'Vendor fence: wrong operator or database'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
   WHERE n.nspname='wokker_vendor_reviews' AND r.rolname='wokker_yandex_storage' AND NOT r.rolcanlogin AND NOT r.rolsuper)
   OR NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname='order_observation_alert_quarantine' AND c.relkind='r' AND c.relowner=n.nspowner AND c.relrowsecurity AND c.relforcerowsecurity)
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname='order_observation_send_generation')
 THEN RAISE EXCEPTION 'Vendor fence: unexpected schema'; END IF;
END $$;
SELECT pg_advisory_xact_lock(572440190);
SELECT pg_advisory_xact_lock(572440191);
SELECT pg_advisory_xact_lock(572440192);
SELECT pg_advisory_xact_lock(572440193);
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
CREATE TABLE wokker_vendor_reviews.order_observation_send_generation(
 fence_generation uuid PRIMARY KEY,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 observation_generation uuid NOT NULL,
 binding_revision uuid NOT NULL,
 mapping_revision uuid NOT NULL,
 release_sha256 text NOT NULL CHECK(release_sha256 ~ '^[0-9a-f]{64}$'),
 stop_evidence_sha256 text NOT NULL CHECK(stop_evidence_sha256 ~ '^[0-9a-f]{64}$'),
 old_runtime_stopped_at timestamptz NOT NULL,
 activated_at timestamptz UNIQUE NOT NULL CHECK(activated_at>=old_runtime_stopped_at)
);
ALTER TABLE wokker_vendor_reviews.order_observation_alert_quarantine
 ADD COLUMN original_state text NOT NULL DEFAULT 'unconfirmed' CHECK(original_state IN ('attempted','unconfirmed')),
 ADD COLUMN fence_generation uuid REFERENCES wokker_vendor_reviews.order_observation_send_generation(fence_generation),
 ADD CONSTRAINT order_observation_alert_quarantine_fence CHECK((original_state='attempted')=(fence_generation IS NOT NULL));
ALTER TABLE wokker_vendor_reviews.order_observation_send_generation ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_send_generation FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_send_generation FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_send_generation TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT ON TABLE wokker_vendor_reviews.order_observation_send_generation TO wokker_yandex_runtime;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
