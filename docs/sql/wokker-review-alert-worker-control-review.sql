-- REVIEW ONLY. No startup migration or production execution.
-- Provision under separate owner approval after all legacy copies quiesce.
CREATE TABLE wokker_vendor_reviews.alert_worker_control (
 singleton boolean PRIMARY KEY CHECK(singleton),
 contract_version integer NOT NULL CHECK(contract_version=1),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 mode text NOT NULL CHECK(mode IN ('off','inline','external')),
 epoch uuid NOT NULL,
 last_attempt timestamptz,
 last_result text CHECK(last_result IN ('none','sent','unconfirmed','suppressed','not_current','not_ready','off'))
);
ALTER TABLE wokker_vendor_reviews.alert_worker_control OWNER TO wokker_yandex_storage;
ALTER TABLE wokker_vendor_reviews.alert_worker_control ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.alert_worker_control FORCE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_vendor_reviews.alert_worker_control FROM PUBLIC, wokker_yandex_runtime;
DO $alert$ DECLARE api_role text;
BEGIN
 FOREACH api_role IN ARRAY ARRAY['anon','authenticated','service_role','authenticator'] LOOP
  IF EXISTS(SELECT FROM pg_roles WHERE rolname=api_role) THEN
   EXECUTE format('REVOKE ALL ON wokker_vendor_reviews.alert_worker_control FROM %I',api_role);
  END IF;
 END LOOP;
END $alert$;
GRANT SELECT, UPDATE(last_result,last_attempt) ON wokker_vendor_reviews.alert_worker_control TO wokker_yandex_runtime;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.alert_worker_control TO wokker_yandex_runtime
 USING (true) WITH CHECK (true);
-- The operator provisions one OFF row with approved owner and fresh epoch.
-- Never grant runtime INSERT, DELETE, mode, owner or epoch update.
