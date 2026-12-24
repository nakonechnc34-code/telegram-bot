-- Dependent on #576 collector and #575 reviews schemas. Manual isolated only.
BEGIN;
CREATE TABLE IF NOT EXISTS wokker_yandex_collector.alert_proof(
 source text PRIMARY KEY CHECK(source IN ('vendor','maps')),
 credential_id uuid NOT NULL REFERENCES wokker_yandex_collector.credential(credential_id),
 binding_revision uuid NOT NULL,
 source_epoch uuid NOT NULL,
 observed_at timestamptz NOT NULL
);
ALTER TABLE wokker_yandex_collector.alert_proof ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_yandex_collector.alert_proof FROM PUBLIC;
COMMIT;
