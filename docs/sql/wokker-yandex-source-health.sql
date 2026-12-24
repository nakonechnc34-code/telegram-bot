-- Isolated candidate only. No startup DDL or grants; dedicated allowlist
-- must be explicitly updated before applying anywhere other than fixture DB.
BEGIN;
CREATE SCHEMA IF NOT EXISTS wokker_yandex_health;
REVOKE ALL ON SCHEMA wokker_yandex_health FROM PUBLIC;
CREATE TABLE IF NOT EXISTS wokker_yandex_health.settings(
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 revision uuid NOT NULL,
 epoch uuid NOT NULL,
 enabled boolean NOT NULL DEFAULT false
);
CREATE TABLE IF NOT EXISTS wokker_yandex_health.status(
 source text PRIMARY KEY CHECK(source IN ('vendor','maps')),
 state text NOT NULL CHECK(state IN ('stopped','source_unverified','source_activity_blocked','source_timeout','incomplete','re_auth_required','baseline_required','ready')),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 revision uuid NOT NULL,
 generation uuid NOT NULL,
 changed_at timestamptz NOT NULL,
 last_attempted_at timestamptz
);
CREATE TABLE IF NOT EXISTS wokker_yandex_health.attempt(
 attempt_id uuid PRIMARY KEY,
 source text NOT NULL CHECK(source IN ('vendor','maps')),
 state text NOT NULL CHECK(state IN ('source_unverified','source_activity_blocked','source_timeout','incomplete','re_auth_required')),
 owner_id bigint NOT NULL CHECK(owner_id>0),
 revision uuid NOT NULL,
 generation uuid NOT NULL,
 credential_id uuid NOT NULL,
 health_epoch uuid NOT NULL,
 outcome text NOT NULL CHECK(outcome IN ('attempted','sending','sent','unconfirmed','suppressed')),
 attempted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE wokker_yandex_health.settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_health.status ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_health.attempt ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_yandex_health FROM PUBLIC;
COMMIT;
