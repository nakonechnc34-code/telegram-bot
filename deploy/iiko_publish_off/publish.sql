-- SYNTHETIC ONLY, after exact #914 fixture schema. No startup or production DDL.
DO $$ BEGIN
 IF current_database() <> 'wokker_iiko_kernel_fixture' OR current_setting('server_version_num')::int/10000 <> 17 THEN
  RAISE EXCEPTION 'fixture-only publication';
 END IF;
END $$;
CREATE ROLE wokker_iiko_qualification_publisher LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
ALTER ROLE wokker_iiko_kernel_writer NOLOGIN;
REVOKE ALL ON DATABASE wokker_iiko_kernel_fixture FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE wokker_iiko_kernel_fixture TO wokker_iiko_qualification_publisher,wokker_iiko_kernel_sales;
CREATE SCHEMA wokker_iiko_publish_lab AUTHORIZATION wokker_iiko_kernel_owner;
SET ROLE wokker_iiko_kernel_owner;
REVOKE ALL ON SCHEMA wokker_iiko_publish_lab FROM PUBLIC;
CREATE TABLE wokker_iiko_publish_lab.approved_scope(
 account uuid,revision uuid,restaurant text,mapping text,department uuid NOT NULL,active bool NOT NULL,
 PRIMARY KEY(account,revision,restaurant,mapping),UNIQUE(account,revision,restaurant,mapping,department),
 FOREIGN KEY(account,revision,restaurant,mapping)
 REFERENCES wokker_iiko_kernel_lab.plan(account,revision,restaurant,mapping)
);
CREATE TABLE wokker_iiko_publish_lab.receipt(
 candidate_sha text PRIMARY KEY CHECK(candidate_sha ~ '^[a-f0-9]{64}$'),
 arm_sha text UNIQUE NOT NULL CHECK(arm_sha ~ '^[a-f0-9]{64}$'),
 ledger_sha text NOT NULL CHECK(ledger_sha ~ '^[a-f0-9]{64}$'),
 batch_sha text UNIQUE NOT NULL CHECK(batch_sha ~ '^[a-f0-9]{64}$'),
 approval_sha text UNIQUE NOT NULL CHECK(approval_sha ~ '^[a-f0-9]{64}$'),
 gate_sha text NOT NULL CHECK(gate_sha ~ '^[a-f0-9]{64}$'),
 gate_db_oid bigint NOT NULL CHECK(gate_db_oid>0),
 qualifier_sha text NOT NULL CHECK(qualifier_sha ~ '^[a-f0-9]{40}$'),
 account uuid NOT NULL,revision uuid NOT NULL,restaurant text NOT NULL,mapping text NOT NULL,
 department uuid NOT NULL,source_finished_at timestamptz NOT NULL,source_observed_at timestamptz NOT NULL,
 published_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(candidate_sha,account,revision,restaurant,mapping),
 FOREIGN KEY(account,revision,restaurant,mapping,department)
 REFERENCES wokker_iiko_publish_lab.approved_scope(account,revision,restaurant,mapping,department)
);
CREATE TABLE wokker_iiko_publish_lab.observation(
 candidate_sha text,business_day date,account uuid NOT NULL,revision uuid NOT NULL,restaurant text NOT NULL,mapping text NOT NULL,
 generation bigint NOT NULL,digest text NOT NULL CHECK(digest ~ '^[a-f0-9]{64}$'),source_observed_at timestamptz NOT NULL,
 PRIMARY KEY(candidate_sha,business_day),
 UNIQUE(candidate_sha,account,revision,restaurant,business_day,generation),
 FOREIGN KEY(candidate_sha,account,revision,restaurant,mapping)
 REFERENCES wokker_iiko_publish_lab.receipt(candidate_sha,account,revision,restaurant,mapping),
 FOREIGN KEY(account,revision,restaurant,business_day,generation)
 REFERENCES wokker_iiko_kernel_lab.snapshot(account,revision,restaurant,business_day,generation)
);
CREATE TABLE wokker_iiko_publish_lab.content_provenance(
 account uuid,revision uuid,restaurant text,business_day date,generation bigint,candidate_sha text NOT NULL,
 PRIMARY KEY(account,revision,restaurant,business_day,generation),
 FOREIGN KEY(candidate_sha,account,revision,restaurant,business_day,generation)
 REFERENCES wokker_iiko_publish_lab.observation(candidate_sha,account,revision,restaurant,business_day,generation)
);
CREATE TABLE wokker_iiko_publish_lab.current_provenance(
 account uuid,revision uuid,restaurant text,business_day date,candidate_sha text NOT NULL,generation bigint NOT NULL,
 PRIMARY KEY(account,revision,restaurant,business_day),
 FOREIGN KEY(candidate_sha,account,revision,restaurant,business_day,generation)
 REFERENCES wokker_iiko_publish_lab.observation(candidate_sha,account,revision,restaurant,business_day,generation),
 FOREIGN KEY(account,revision,restaurant,business_day)
 REFERENCES wokker_iiko_kernel_lab.publication(account,revision,restaurant,business_day)
);
-- Certified fixture reader only: reject any missing/mismatched provenance links,
-- exact current #914 freshness remains authoritative. Never updates observed_at.
CREATE VIEW wokker_iiko_publish_lab.qualified_current WITH(security_barrier=true) AS
 SELECT s.*,p.candidate_sha AS observation_candidate_sha,c.candidate_sha AS content_candidate_sha,
        r.arm_sha,r.ledger_sha,r.approval_sha,r.source_finished_at
 FROM wokker_iiko_kernel_lab.sales_current s
 JOIN wokker_iiko_publish_lab.current_provenance p USING(account,revision,restaurant,business_day,generation)
 JOIN wokker_iiko_publish_lab.observation o ON
    (o.candidate_sha,o.account,o.revision,o.restaurant,o.business_day,o.generation,o.digest,o.mapping,o.source_observed_at)
    =(p.candidate_sha,s.account,s.revision,s.restaurant,s.business_day,s.generation,s.digest,s.mapping,s.observed_at)
 JOIN wokker_iiko_publish_lab.content_provenance c ON
    (c.account,c.revision,c.restaurant,c.business_day,c.generation)=(s.account,s.revision,s.restaurant,s.business_day,s.generation)
 JOIN wokker_iiko_publish_lab.observation co ON
    (co.candidate_sha,co.account,co.revision,co.restaurant,co.business_day,co.generation,co.digest,co.mapping)
    =(c.candidate_sha,s.account,s.revision,s.restaurant,s.business_day,s.generation,s.digest,s.mapping)
 JOIN wokker_iiko_publish_lab.receipt r ON r.candidate_sha=p.candidate_sha
 JOIN wokker_iiko_publish_lab.approved_scope q ON
    (q.account,q.revision,q.restaurant,q.mapping,q.department)=(s.account,s.revision,s.restaurant,s.mapping,r.department)
 WHERE q.active;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_iiko_publish_lab FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_iiko_kernel_lab,wokker_iiko_publish_lab TO wokker_iiko_qualification_publisher;
GRANT SELECT ON wokker_iiko_kernel_lab.account,wokker_iiko_kernel_lab.plan,wokker_iiko_kernel_lab.snapshot,
                wokker_iiko_kernel_lab.publication TO wokker_iiko_qualification_publisher;
GRANT UPDATE(logical_bytes,version_count) ON wokker_iiko_kernel_lab.account TO wokker_iiko_qualification_publisher;
GRANT UPDATE(state) ON wokker_iiko_kernel_lab.plan TO wokker_iiko_qualification_publisher;
GRANT INSERT ON wokker_iiko_kernel_lab.snapshot,wokker_iiko_kernel_lab.publication TO wokker_iiko_qualification_publisher;
GRANT UPDATE(generation,observed_at) ON wokker_iiko_kernel_lab.publication TO wokker_iiko_qualification_publisher;
GRANT SELECT ON ALL TABLES IN SCHEMA wokker_iiko_publish_lab TO wokker_iiko_qualification_publisher;
GRANT INSERT ON wokker_iiko_publish_lab.receipt,wokker_iiko_publish_lab.observation,
                wokker_iiko_publish_lab.content_provenance,wokker_iiko_publish_lab.current_provenance TO wokker_iiko_qualification_publisher;
GRANT UPDATE(candidate_sha,generation) ON wokker_iiko_publish_lab.current_provenance TO wokker_iiko_qualification_publisher;
GRANT USAGE ON SCHEMA wokker_iiko_publish_lab TO wokker_iiko_kernel_sales;
GRANT SELECT ON wokker_iiko_publish_lab.qualified_current TO wokker_iiko_kernel_sales;
RESET ROLE;
