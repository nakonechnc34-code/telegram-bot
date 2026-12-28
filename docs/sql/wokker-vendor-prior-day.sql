-- Operator-only, explicit approved rollout. Never startup DDL.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='30s';
DO $prior_guard$
BEGIN
 IF current_database()<>'postgres' OR session_user<>'postgres' OR current_user<>'postgres'
    OR current_setting('server_version_num')::integer NOT BETWEEN 170000 AND 179999
    OR NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolcreaterole AND rolbypassrls AND NOT rolsuper)
 THEN RAISE EXCEPTION 'Vendor prior lane: wrong operator or database'; END IF;
 IF (SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres')<>1
 OR NOT EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member JOIN pg_roles g ON g.oid=m.grantor
       WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres' AND g.rolname='supabase_admin'
        AND m.admin_option AND NOT m.inherit_option AND NOT m.set_option)
 THEN RAISE EXCEPTION 'Vendor prior lane: unexpected existing operator membership'; END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid=n.nspowner
   WHERE n.nspname='wokker_vendor_reviews' AND r.rolname='wokker_yandex_storage' AND NOT r.rolcanlogin AND NOT r.rolsuper)
   OR (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_seen','order_observation_auto_receipt',
       'order_observation_deferred_comment','order_observation_route','order_observation_alert_claim','order_observation_cutover_claim')
       AND c.relkind='r' AND c.relowner=n.nspowner)<>6
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_prior_day_approval','order_observation_prior_day_claim'))
 THEN RAISE EXCEPTION 'Vendor prior lane: unexpected schema'; END IF;
END $prior_guard$;
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT FALSE GRANTED BY postgres;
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
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
DO $prior_guard$
BEGIN
 IF (SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres')<>1
 OR NOT EXISTS(SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid
       JOIN pg_roles p ON p.oid=m.member JOIN pg_roles g ON g.oid=m.grantor
       WHERE r.rolname='wokker_yandex_storage' AND p.rolname='postgres' AND g.rolname='supabase_admin'
        AND m.admin_option AND NOT m.inherit_option AND NOT m.set_option)
 THEN RAISE EXCEPTION 'Vendor prior lane: operator membership was not preserved'; END IF;
END $prior_guard$;
COMMIT;
