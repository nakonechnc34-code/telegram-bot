-- REVIEW ONLY: provision a NEW independently qualified projection, not a restored/live DB.
-- No activation, INSERT, grants to existing app roles, or startup migration.
DO $$ BEGIN
 IF current_database() NOT IN ('wokker_iiko_kernel_fixture','wokker_iiko_kernel_private')
    OR current_setting('server_version_num') <> '170012'
    OR inet_server_addr() IS NOT NULL OR current_setting('listen_addresses') <> ''
 THEN RAISE EXCEPTION 'private projection identity HOLD'; END IF;
END $$;
CREATE ROLE wokker_sales_private_reader LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
ALTER ROLE wokker_sales_private_reader SET default_transaction_read_only TO on;
DO $$ BEGIN
 EXECUTE format('GRANT CONNECT ON DATABASE %I TO wokker_sales_private_reader',current_database());
END $$;
CREATE SCHEMA wokker_sales_private AUTHORIZATION wokker_iiko_kernel_owner;
SET ROLE wokker_iiko_kernel_owner;
REVOKE ALL ON SCHEMA wokker_sales_private FROM PUBLIC;
CREATE TABLE wokker_sales_private.binding(
 singleton bool PRIMARY KEY DEFAULT true CHECK(singleton),
 binding_sha text NOT NULL CHECK(binding_sha ~ '^[a-f0-9]{64}$'),
 company_sha text NOT NULL CHECK(company_sha ~ '^[a-f0-9]{64}$'),
 source_proof_sha text NOT NULL CHECK(source_proof_sha ~ '^[a-f0-9]{64}$'),
 source_kind text NOT NULL CHECK(source_kind IN ('SYNTHETIC_PROJECTION_V1','IIKO_CURRENT_QUALIFIED_V1')),
 account uuid NOT NULL,revision uuid NOT NULL,restaurant text COLLATE "C" NOT NULL,mapping text NOT NULL,
 department uuid NOT NULL,candidate_sha text NOT NULL,arm_sha text NOT NULL,ledger_sha text NOT NULL,
 approval_sha text NOT NULL,gate_sha text NOT NULL,observed_at timestamptz NOT NULL,
 expires_at timestamptz NOT NULL,active bool NOT NULL,
 CHECK(observed_at<expires_at),
 FOREIGN KEY(account,revision,restaurant,mapping,department)
 REFERENCES wokker_iiko_publish_lab.approved_scope(account,revision,restaurant,mapping,department),
 FOREIGN KEY(candidate_sha,account,revision,restaurant,mapping)
 REFERENCES wokker_iiko_publish_lab.receipt(candidate_sha,account,revision,restaurant,mapping)
);
CREATE VIEW wokker_sales_private.current_rows WITH(security_barrier=true) AS
 SELECT b.binding_sha,b.company_sha,b.source_proof_sha,b.source_kind,b.expires_at,
        s.account,s.revision,s.restaurant,s.mapping,r.department,s.business_day,s.generation,s.observed_at,
        s.payload,s.digest,s.freshness,s.observation_candidate_sha,s.content_candidate_sha,
        r.arm_sha,r.ledger_sha,r.approval_sha,r.gate_sha,r.source_finished_at,r.qualifier_sha
 FROM wokker_sales_private.binding b
 JOIN wokker_iiko_publish_lab.qualified_current s USING(account,revision,restaurant,mapping)
 JOIN wokker_iiko_publish_lab.receipt r ON r.candidate_sha=s.observation_candidate_sha
 WHERE b.active AND clock_timestamp()<b.expires_at
   AND (b.candidate_sha,b.arm_sha,b.ledger_sha,b.approval_sha,b.gate_sha,b.department,b.observed_at)
       =(r.candidate_sha,r.arm_sha,r.ledger_sha,r.approval_sha,r.gate_sha,r.department,s.observed_at)
   AND ((current_database()='wokker_iiko_kernel_fixture' AND b.source_kind='SYNTHETIC_PROJECTION_V1')
      OR (current_database()='wokker_iiko_kernel_private' AND b.source_kind='IIKO_CURRENT_QUALIFIED_V1'));
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_sales_private FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_sales_private TO wokker_sales_private_reader;
GRANT SELECT ON wokker_sales_private.current_rows TO wokker_sales_private_reader;
RESET ROLE;
