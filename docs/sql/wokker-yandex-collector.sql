-- Manual operator migration; OFF. Isolated copy first, verified runtime
-- least privilege, no startup migration or production grants.
BEGIN;
CREATE SCHEMA IF NOT EXISTS wokker_yandex_collector;
REVOKE ALL ON SCHEMA wokker_yandex_collector FROM PUBLIC;
CREATE TABLE IF NOT EXISTS wokker_yandex_collector.credential(
 credential_id uuid PRIMARY KEY,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 scope text NOT NULL CHECK(scope IN ('vendor_reviews','maps_reviews','vendor_digest','vendor_ratings','maps_ratings')),
 token_digest text NOT NULL CHECK(token_digest ~ '^[0-9a-f]{64}$'),
 coverage jsonb NOT NULL CHECK(jsonb_typeof(coverage)='array' AND jsonb_array_length(coverage) BETWEEN 1 AND 200),
 mapping_revision uuid NOT NULL,
 binding_revision uuid,
 source_proof_generation uuid,
 issued_at timestamptz NOT NULL,
 expires_at timestamptz NOT NULL CHECK(expires_at>issued_at AND expires_at<=issued_at+INTERVAL '30 days'),
 revoked_at timestamptz,
 last_attempted_at timestamptz,
 last_accepted_at timestamptz,
 last_request_digest text CHECK(last_request_digest ~ '^[0-9a-f]{64}$'),
 last_count integer CHECK(last_count BETWEEN 0 AND 2000),
 CHECK ((scope IN ('vendor_reviews','maps_reviews'))=(binding_revision IS NOT NULL)),
 CHECK ((scope IN ('vendor_reviews','maps_reviews'))=(source_proof_generation IS NOT NULL)),
 CHECK ((last_request_digest IS NULL)=(last_count IS NULL)),
 CHECK ((last_request_digest IS NULL)=(last_accepted_at IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS yandex_collector_current_scope
 ON wokker_yandex_collector.credential(owner_id,scope) WHERE revoked_at IS NULL;
CREATE TABLE IF NOT EXISTS wokker_yandex_collector.audit(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 credential_id uuid NOT NULL REFERENCES wokker_yandex_collector.credential(credential_id),
 scope text NOT NULL CHECK(scope IN ('vendor_reviews','maps_reviews','vendor_digest','vendor_ratings','maps_ratings')),
 event text NOT NULL CHECK(event IN ('minted','rotated','revoked','accepted','rejected')),
 row_count integer CHECK(row_count BETWEEN 0 AND 2000),
 observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK ((event='accepted')=(row_count IS NOT NULL))
);
ALTER TABLE wokker_yandex_collector.credential ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_yandex_collector.audit ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_yandex_collector FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA wokker_yandex_collector FROM PUBLIC;
COMMIT;
