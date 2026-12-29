-- REVIEW ONLY. No startup migration or production execution authorized.
-- Roles separately provisioned; owner NOLOGIN, runtime dedicated LOGIN
-- NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS, no memberships.
CREATE SCHEMA wokker_iiko_admission AUTHORIZATION wokker_iiko_gate_owner;
SET ROLE wokker_iiko_gate_owner;
REVOKE ALL ON SCHEMA wokker_iiko_admission FROM PUBLIC;
CREATE TABLE wokker_iiko_admission.account (
 account uuid PRIMARY KEY, revision uuid NOT NULL, active boolean NOT NULL DEFAULT FALSE,
 credential_fingerprint text NOT NULL CHECK(credential_fingerprint ~ '^[0-9a-f]{64}$'),
 cloud_credential_fingerprint text CHECK(cloud_credential_fingerprint ~ '^[0-9a-f]{64}$'),
 cloud_plan_fingerprint text CHECK(cloud_plan_fingerprint ~ '^[0-9a-f]{64}$'),
 cloud_owner_verified boolean NOT NULL DEFAULT FALSE,
 creator_admin_only boolean NOT NULL DEFAULT FALSE,
 company_key_fingerprint text CHECK(company_key_fingerprint ~ '^[0-9a-f]{64}$'),
 roster_credential_fingerprint text CHECK(roster_credential_fingerprint ~ '^[0-9a-f]{64}$'),
 company_key_verified boolean NOT NULL DEFAULT FALSE,
 cloud_reuses_roster_verified boolean NOT NULL DEFAULT FALSE,
 CHECK(NOT cloud_reuses_roster_verified OR (company_key_verified AND cloud_owner_verified)),
 CHECK(NOT company_key_verified OR (company_key_fingerprint IS NOT NULL AND roster_credential_fingerprint IS NOT NULL)),
 CHECK(NOT cloud_owner_verified OR (cloud_credential_fingerprint IS NOT NULL AND cloud_plan_fingerprint IS NOT NULL)),
 owner_verified boolean NOT NULL DEFAULT FALSE,shared_verified boolean NOT NULL DEFAULT FALSE,
 account_seconds integer NOT NULL CHECK(account_seconds BETWEEN 1 AND 300),
 bucket_seconds integer NOT NULL CHECK(bucket_seconds BETWEEN 1 AND 3600),
 lease_seconds integer NOT NULL CHECK(lease_seconds BETWEEN 30 AND 300),
 ledger_limit integer NOT NULL CHECK(ledger_limit BETWEEN 1000 AND 1000000),
 owner uuid,request uuid,lease_until timestamptz,
 observed_at timestamptz NOT NULL DEFAULT '-infinity',
 not_before timestamptz NOT NULL DEFAULT '-infinity',
 held boolean NOT NULL DEFAULT FALSE,
 CHECK((owner IS NULL AND request IS NULL AND lease_until IS NULL)
    OR (owner IS NOT NULL AND request IS NOT NULL AND lease_until IS NOT NULL))
);
CREATE TABLE wokker_iiko_admission.method (
 account uuid REFERENCES wokker_iiko_admission.account(account),
 bucket text NOT NULL, not_before timestamptz NOT NULL DEFAULT '-infinity',
 PRIMARY KEY(account,bucket)
);
CREATE TABLE wokker_iiko_admission.attempt (
 account uuid REFERENCES wokker_iiko_admission.account(account),
 request uuid NOT NULL,owner uuid NOT NULL,lane text NOT NULL,method text NOT NULL,
 state text NOT NULL CHECK(state IN ('claimed','complete','limited','uncertain')),
 limited_recorded boolean NOT NULL DEFAULT FALSE,
 PRIMARY KEY(account,request), UNIQUE(account,owner)
);
ALTER TABLE wokker_iiko_admission.account ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.account FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.method ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.method FORCE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.attempt ENABLE ROW LEVEL SECURITY;
ALTER TABLE wokker_iiko_admission.attempt FORCE ROW LEVEL SECURITY;
CREATE POLICY account_owner ON wokker_iiko_admission.account TO wokker_iiko_gate_owner USING(true) WITH CHECK(true);
CREATE POLICY method_owner ON wokker_iiko_admission.method TO wokker_iiko_gate_owner USING(true) WITH CHECK(true);
CREATE POLICY attempt_owner ON wokker_iiko_admission.attempt TO wokker_iiko_gate_owner USING(true) WITH CHECK(true);
CREATE POLICY account_runtime ON wokker_iiko_admission.account TO wokker_iiko_gate_runtime USING(true) WITH CHECK(true);
CREATE POLICY method_runtime ON wokker_iiko_admission.method TO wokker_iiko_gate_runtime USING(true) WITH CHECK(true);
CREATE POLICY attempt_runtime ON wokker_iiko_admission.attempt TO wokker_iiko_gate_runtime USING(true) WITH CHECK(true);
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_iiko_admission FROM PUBLIC;
-- Remove any host-specific default API-role grants on these new objects only.
DO $$
DECLARE role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY['anon','authenticated','service_role'] LOOP
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
            EXECUTE format('REVOKE ALL ON SCHEMA wokker_iiko_admission FROM %I',role_name);
            EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA wokker_iiko_admission FROM %I',role_name);
        END IF;
    END LOOP;
END $$;
GRANT USAGE ON SCHEMA wokker_iiko_admission TO wokker_iiko_gate_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA wokker_iiko_admission TO wokker_iiko_gate_runtime;
GRANT UPDATE(owner,request,lease_until,observed_at,not_before,held) ON wokker_iiko_admission.account TO wokker_iiko_gate_runtime;
GRANT UPDATE(not_before) ON wokker_iiko_admission.method TO wokker_iiko_gate_runtime;
GRANT INSERT ON wokker_iiko_admission.attempt TO wokker_iiko_gate_runtime;
GRANT UPDATE(state,limited_recorded) ON wokker_iiko_admission.attempt TO wokker_iiko_gate_runtime;
RESET ROLE;
-- No grant row, bucket rows, credentials, or activation here. Real grant must
-- be provisioned by owner only after full shared consumer qualification.
