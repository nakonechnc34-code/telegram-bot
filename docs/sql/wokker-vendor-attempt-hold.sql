-- Staged independent attempted HOLD ledger. No state mutation, provider calls,
-- history rewrite, startup DDL or proof of older runtime termination.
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
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname IN ('order_observation_feed','order_observation_seen','order_observation_second_binding','order_observation_route','order_observation_auto_receipt','order_observation_alert_claim','order_observation_cutover_recovery','order_observation_cutover_claim','order_observation_cutover_quarantine','order_observation_deferred_comment','order_observation_alert_quarantine') AND c.relkind='r' AND c.relowner=n.nspowner)<>11
   OR EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
       WHERE n.nspname='wokker_vendor_reviews' AND c.relname='order_observation_attempt_hold')
 THEN RAISE EXCEPTION 'Vendor observation: unexpected schema'; END IF;
 IF EXISTS(SELECT 1 FROM pg_auth_members m
   WHERE m.roleid='wokker_yandex_storage'::regrole AND m.member=current_user::regrole AND m.grantor=current_user::regrole)
 THEN RAISE EXCEPTION 'Vendor hold: existing operator storage membership'; END IF;
 PERFORM set_config('wokker.vendor_hold_membership_before',
   (SELECT COALESCE(jsonb_agg(jsonb_build_array(m.grantor,m.admin_option,m.inherit_option,m.set_option) ORDER BY m.grantor),'[]'::jsonb)::text
      FROM pg_auth_members m WHERE m.roleid='wokker_yandex_storage'::regrole AND m.member=current_user::regrole),true);
END $$;
SELECT pg_advisory_xact_lock(572440190);
SELECT pg_advisory_xact_lock(572440191);
SELECT pg_advisory_xact_lock(572440192);
SELECT pg_advisory_xact_lock(572440193);
GRANT wokker_yandex_storage TO postgres WITH SET TRUE, INHERIT TRUE GRANTED BY postgres;
SET LOCAL ROLE wokker_yandex_storage;
-- Immutable owner hold; an unknown outcome is not cancelled/sent/suppressed.
CREATE TABLE wokker_vendor_reviews.order_observation_attempt_hold(
 observation_hash text PRIMARY KEY REFERENCES wokker_vendor_reviews.order_observation_alert_claim(observation_hash) CHECK(observation_hash ~ '^[0-9a-f]{64}$'),
 snapshot_sha256 text NOT NULL REFERENCES wokker_vendor_reviews.order_observation_auto_receipt(snapshot_sha256),
 proof_epoch uuid NOT NULL,
 proof_sha256 text NOT NULL CHECK(proof_sha256 ~ '^[0-9a-f]{64}$'),
 route_sha256 text NOT NULL CHECK(route_sha256 ~ '^[0-9a-f]{64}$'),
 binding_revision uuid NOT NULL,
 claimed_at timestamptz NOT NULL,
 owner_id bigint NOT NULL CHECK(owner_id>0),
 approved_at timestamptz NOT NULL CHECK(approved_at>=claimed_at),
 decision_digest text NOT NULL CHECK(decision_digest ~ '^[0-9a-f]{64}$'),
 original_state text NOT NULL DEFAULT 'attempted' CHECK(original_state='attempted')
);
ALTER TABLE wokker_vendor_reviews.order_observation_attempt_hold ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_vendor_reviews.order_observation_attempt_hold FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE wokker_vendor_reviews.order_observation_attempt_hold FROM PUBLIC;
CREATE POLICY scoped_runtime ON wokker_vendor_reviews.order_observation_attempt_hold TO wokker_yandex_runtime USING(true) WITH CHECK(true);
GRANT SELECT,INSERT ON TABLE wokker_vendor_reviews.order_observation_attempt_hold TO wokker_yandex_runtime;
DO $$
BEGIN
 IF EXISTS(SELECT 1 FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
       WHERE c.oid='wokker_vendor_reviews.order_observation_attempt_hold'::regclass
         AND a.grantee<>c.relowner
         AND (a.grantee<>'wokker_yandex_runtime'::regrole OR a.is_grantable
              OR a.privilege_type NOT IN ('SELECT','INSERT')))
    OR (SELECT count(*) FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
        WHERE c.oid='wokker_vendor_reviews.order_observation_attempt_hold'::regclass
          AND a.grantee='wokker_yandex_runtime'::regrole AND NOT a.is_grantable
          AND a.privilege_type IN ('SELECT','INSERT'))<>2
 THEN RAISE EXCEPTION 'Vendor hold: unexpected ACL'; END IF;
END $$;
RESET ROLE;
REVOKE wokker_yandex_storage FROM postgres GRANTED BY postgres;
DO $$
BEGIN
 IF current_setting('wokker.vendor_hold_membership_before',true) IS DISTINCT FROM
   (SELECT COALESCE(jsonb_agg(jsonb_build_array(m.grantor,m.admin_option,m.inherit_option,m.set_option) ORDER BY m.grantor),'[]'::jsonb)::text
      FROM pg_auth_members m WHERE m.roleid='wokker_yandex_storage'::regrole AND m.member=current_user::regrole)
 THEN RAISE EXCEPTION 'Vendor hold: operator membership changed'; END IF;
END $$;
COMMIT;
