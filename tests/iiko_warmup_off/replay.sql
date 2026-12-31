-- Separate synthetic replay compartment. Never load into a production/restored cluster.
DO $$ BEGIN
 IF current_database() <> 'wokker_iiko_replay_fixture' OR current_setting('server_version_num')::int/10000 <> 17 THEN
  RAISE EXCEPTION 'fixture only';
 END IF;
END $$;
CREATE ROLE replay_owner NOLOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
CREATE ROLE replay_writer LOGIN PASSWORD '__REPLAY_WRITER__' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION NOINHERIT;
CREATE ROLE replay_reader LOGIN PASSWORD '__REPLAY_READER__' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION NOINHERIT;
REVOKE ALL ON DATABASE wokker_iiko_replay_fixture FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE wokker_iiko_replay_fixture TO replay_writer,replay_reader;
CREATE SCHEMA iiko_replay_lab AUTHORIZATION replay_owner;
SET ROLE replay_owner;
REVOKE ALL ON SCHEMA iiko_replay_lab FROM PUBLIC;
CREATE TABLE iiko_replay_lab.account(
 account uuid NOT NULL,revision uuid NOT NULL,active bool NOT NULL,origin text NOT NULL,
 logical_bytes bigint NOT NULL DEFAULT 0 CHECK(logical_bytes BETWEEN 0 AND 67108864),
 version_count bigint NOT NULL DEFAULT 0 CHECK(version_count BETWEEN 0 AND 8192),
 receipt_count bigint NOT NULL DEFAULT 0 CHECK(receipt_count BETWEEN 0 AND 1024),
 PRIMARY KEY(account,revision)
);
CREATE TABLE iiko_replay_lab.scope(
 account uuid,revision uuid,restaurant text CHECK(restaurant ~ '^[A-Za-z0-9_-]{1,100}$'),
 mapping text CHECK(mapping ~ '^[a-f0-9]{64}$') NOT NULL,active bool NOT NULL,
 PRIMARY KEY(account,revision,restaurant),UNIQUE(account,revision,restaurant,mapping),
 FOREIGN KEY(account,revision) REFERENCES iiko_replay_lab.account(account,revision)
);
CREATE TABLE iiko_replay_lab.snapshot(
 account uuid,revision uuid,restaurant text,mapping text NOT NULL,business_day date,
 source_generation bigint CHECK(source_generation BETWEEN 1 AND 2048),
 content_observed_at timestamptz NOT NULL,digest text CHECK(digest ~ '^[a-f0-9]{64}$') NOT NULL,
 content_export_sha text NOT NULL CHECK(content_export_sha ~ '^[a-f0-9]{64}$'),
 payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='array' AND jsonb_array_length(payload) BETWEEN 1 AND 500
  AND octet_length(payload::text)<=300000),
 PRIMARY KEY(account,revision,restaurant,business_day,source_generation),
 FOREIGN KEY(account,revision,restaurant,mapping) REFERENCES iiko_replay_lab.scope(account,revision,restaurant,mapping)
);
CREATE TABLE iiko_replay_lab.receipt(
 export_sha text PRIMARY KEY CHECK(export_sha ~ '^[a-f0-9]{64}$'), account uuid NOT NULL,revision uuid NOT NULL,
 scope_sha text NOT NULL CHECK(scope_sha ~ '^[a-f0-9]{64}$'),origin text NOT NULL,
 captured_at timestamptz NOT NULL,imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 snapshots int NOT NULL CHECK(snapshots BETWEEN 2 AND 512),
 UNIQUE(export_sha,account,revision),
 FOREIGN KEY(account,revision) REFERENCES iiko_replay_lab.account(account,revision)
);
ALTER TABLE iiko_replay_lab.snapshot ADD FOREIGN KEY(content_export_sha,account,revision)
 REFERENCES iiko_replay_lab.receipt(export_sha,account,revision);
CREATE TABLE iiko_replay_lab.publication(
 account uuid,revision uuid,restaurant text,business_day date,source_generation bigint NOT NULL,
 source_observed_at timestamptz NOT NULL,source_freshness text NOT NULL CHECK(source_freshness IN ('fresh','refreshing','stale')),
 export_sha text NOT NULL,
 FOREIGN KEY(export_sha,account,revision) REFERENCES iiko_replay_lab.receipt(export_sha,account,revision),
 PRIMARY KEY(account,revision,restaurant,business_day),
 FOREIGN KEY(account,revision,restaurant,business_day,source_generation)
  REFERENCES iiko_replay_lab.snapshot(account,revision,restaurant,business_day,source_generation)
);
-- Historical-only: not #914 sales_current, no automatic lease/freshness promotion.
CREATE VIEW iiko_replay_lab.historical_last_good WITH(security_barrier=true) AS
 SELECT s.account,s.revision,s.restaurant,s.mapping,s.business_day,s.source_generation,
  s.content_observed_at,p.source_observed_at,p.source_freshness,s.digest,s.payload,
  r.origin,r.captured_at AS observed_captured_at,origin_receipt.captured_at AS content_captured_at,
  s.content_export_sha,p.export_sha AS observed_export_sha,'historical_last_good_only'::text AS replay_status
 FROM iiko_replay_lab.publication p
 JOIN iiko_replay_lab.snapshot s USING(account,revision,restaurant,business_day,source_generation)
 JOIN iiko_replay_lab.receipt r ON r.export_sha=p.export_sha
 JOIN iiko_replay_lab.receipt origin_receipt ON origin_receipt.export_sha=s.content_export_sha
 JOIN iiko_replay_lab.scope q ON (q.account,q.revision,q.restaurant)=(s.account,s.revision,s.restaurant)
 JOIN iiko_replay_lab.account a ON (a.account,a.revision)=(s.account,s.revision)
 WHERE a.active AND q.active AND q.mapping=s.mapping;
REVOKE ALL ON ALL TABLES IN SCHEMA iiko_replay_lab FROM PUBLIC;
GRANT USAGE ON SCHEMA iiko_replay_lab TO replay_writer,replay_reader;
GRANT SELECT ON iiko_replay_lab.account,iiko_replay_lab.scope,iiko_replay_lab.snapshot,
 iiko_replay_lab.publication,iiko_replay_lab.receipt TO replay_writer;
GRANT UPDATE(logical_bytes,version_count,receipt_count) ON iiko_replay_lab.account TO replay_writer;
GRANT INSERT ON iiko_replay_lab.snapshot,iiko_replay_lab.receipt,iiko_replay_lab.publication TO replay_writer;
GRANT UPDATE(source_generation,source_observed_at,source_freshness,export_sha) ON iiko_replay_lab.publication TO replay_writer;
GRANT SELECT ON iiko_replay_lab.historical_last_good TO replay_reader;
RESET ROLE;
