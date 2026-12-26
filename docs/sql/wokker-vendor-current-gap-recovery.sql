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
   OR EXISTS(SELECT 1 FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='wokker_vendor_reviews' AND c.relname='order_observation_cutover_recovery' AND a.attname='auto_snapshot_sha256' AND NOT a.attisdropped)
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
END $$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- Legacy #654 receipts retain their actual activation and original date check.
-- Later #653 prepared-current receipts use a separate immutable FK origin.
DO $$
DECLARE old_name text; matches integer;
BEGIN
 SELECT count(*),min(conname::text) INTO matches,old_name FROM pg_constraint
 WHERE conrelid='wokker_vendor_reviews.order_observation_cutover_recovery'::regclass
   AND contype='c' AND lower(regexp_replace(pg_get_constraintdef(oid),'[[:space:]()]','','g'))
      ='checkfeed_observed_at<=activation_atandactivation_at<=authorized_at';
 IF matches<>1 THEN RAISE EXCEPTION 'Vendor observation: unexpected legacy origin constraint'; END IF;
 EXECUTE format('ALTER TABLE wokker_vendor_reviews.order_observation_cutover_recovery DROP CONSTRAINT %I',old_name);
END $$;
ALTER TABLE wokker_vendor_reviews.order_observation_cutover_recovery
 ADD COLUMN auto_snapshot_sha256 text REFERENCES wokker_vendor_reviews.order_observation_auto_receipt(snapshot_sha256)
 CHECK(auto_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 ADD CONSTRAINT recovery_origin_times CHECK(
  (auto_snapshot_sha256 IS NULL AND feed_observed_at<=activation_at AND activation_at<=authorized_at)
  OR (auto_snapshot_sha256 IS NOT NULL AND activation_at<feed_observed_at AND feed_observed_at<=authorized_at)
 );
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
COMMIT;
