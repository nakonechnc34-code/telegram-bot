-- Draft contract only: no production change or grants. Run in isolated PG17 first.
-- Separate lane preserves deferred seen rows pending until confirmed provider success.
-- Unknown attempts are never retried. No existing alert/cutover claim semantics changed.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
DO $ BEGIN
 IF current_database()<>'yandex_collector_test' OR session_user<>'collector_ci' OR current_user<>'collector_ci'
 THEN RAISE EXCEPTION 'Prior day claim: lab only'; END IF;
END $;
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
ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_claim ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_prior_day_claim FORCE ROW LEVEL SECURITY;
REVOKE ALL ON wokker_vendor_reviews.order_observation_prior_day_claim FROM PUBLIC;
COMMIT;
-- No policy/grant/owner transfer yet; actual runtime role/ACL and retention
-- must be verified, and every other send/recovery/disposition path must fence
-- this ledger even with feature OFF before any deployment.
