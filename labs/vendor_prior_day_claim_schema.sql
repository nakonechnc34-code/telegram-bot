-- Exact table/ACL body of operator migration in disposable PG17 only.
BEGIN;
SET LOCAL search_path=pg_catalog;
DO $$ BEGIN
 IF current_database()<>'yandex_collector_test' OR session_user<>'collector_ci' OR current_user<>'collector_ci'
 OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
 THEN RAISE EXCEPTION 'Prior day claim: lab only'; END IF;
END $$;
SET LOCAL ROLE wokker_yandex_storage;
CREATE TABLE wokker_vendor_reviews.order_observation_prior_day_approval (
 approval_id uuid PRIMARY KEY,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 decision_digest text UNIQUE NOT NULL CHECK(decision_digest ~ '^[0-9a-f]{64}$'),
 route_sha256 text NOT NULL CHECK(route_sha256 ~ '^[0-9a-f]{64}$'),
 grant_sha256 text NOT NULL CHECK(grant_sha256 ~ '^[0-9a-f]{64}$'),
 base_grant_sha256 text NOT NULL CHECK(base_grant_sha256 ~ '^[0-9a-f]{64}$'),
 not_before timestamptz NOT NULL,
 until timestamptz NOT NULL CHECK(until>not_before AND until<=not_before+interval '30 minutes'),
 entries jsonb NOT NULL CHECK(jsonb_typeof(entries)='array' AND jsonb_array_length(entries) BETWEEN 1 AND 35)
);
CREATE TABLE wokker_vendor_reviews.order_observation_prior_day_claim (
 observation_hash text PRIMARY KEY CHECK(observation_hash ~ '^[0-9a-f]{64}$'),
 receipt_id uuid NOT NULL UNIQUE,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 origin_receipt_sha256 text NOT NULL CHECK(origin_receipt_sha256 ~ '^[0-9a-f]{64}$'),
 manifest_sha256 text NOT NULL UNIQUE CHECK(manifest_sha256 ~ '^[0-9a-f]{64}$'),
 proof_sha256 text NOT NULL CHECK(proof_sha256 ~ '^[0-9a-f]{64}$'),
 route_sha256 text NOT NULL CHECK(route_sha256 ~ '^[0-9a-f]{64}$'),
 binding_revision uuid NOT NULL,
 chat_id bigint NOT NULL,
 topic_id bigint,
 claimed_at timestamptz NOT NULL,
 state text NOT NULL CHECK(state IN ('attempted','unconfirmed','sent')),
 provider_receipt bigint,
 CHECK ((state='sent' AND provider_receipt IS NOT NULL AND provider_receipt>0)
          OR (state<>'sent' AND provider_receipt IS NULL)),
 UNIQUE(chat_id,provider_receipt)
);
ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_approval ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_approval FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_claim ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_claim FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_prior_day_approval,wokker_vendor_reviews.order_observation_prior_day_claim FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_prior_day_approval TO wokker_yandex_runtime USING(true) WITH CHECK(true);
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_prior_day_approval,wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime;
GRANT UPDATE(state,provider_receipt) ON TABLE wokker_vendor_reviews.order_observation_prior_day_claim TO wokker_yandex_runtime;
RESET ROLE;
COMMIT;
