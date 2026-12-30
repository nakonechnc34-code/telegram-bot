-- Доказательство только в изолированной тестовой PostgreSQL, не миграция Production.
DO $$ BEGIN
 IF current_database() <> 'wokker_iiko_kernel_fixture' OR current_setting('server_version_num')::int/10000 <> 17 THEN
  RAISE EXCEPTION 'fixture only';
 END IF;
END $$;
CREATE ROLE wokker_iiko_kernel_owner NOLOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION;
CREATE ROLE wokker_iiko_kernel_writer LOGIN PASSWORD 'synthetic_writer_only' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION NOINHERIT;
CREATE ROLE wokker_iiko_kernel_sales LOGIN PASSWORD 'synthetic_reader_only' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION NOINHERIT;
CREATE SCHEMA wokker_iiko_kernel_lab AUTHORIZATION wokker_iiko_kernel_owner;
SET ROLE wokker_iiko_kernel_owner;
SET search_path=pg_catalog;
REVOKE ALL ON SCHEMA wokker_iiko_kernel_lab FROM PUBLIC;
CREATE TABLE wokker_iiko_kernel_lab.account(
 account uuid PRIMARY KEY,revision uuid NOT NULL,active boolean NOT NULL,
 owner uuid,claimed_at timestamptz,held boolean NOT NULL DEFAULT false,
 not_before timestamptz NOT NULL DEFAULT '-infinity',
 logical_bytes bigint NOT NULL DEFAULT 0 CHECK(logical_bytes BETWEEN 0 AND 67108864),
 version_count bigint NOT NULL DEFAULT 0 CHECK(version_count BETWEEN 0 AND 8192),
 UNIQUE(account,revision),CHECK ((owner IS NULL)=(claimed_at IS NULL))
);
CREATE TABLE wokker_iiko_kernel_lab.plan(
 account uuid,revision uuid,restaurant text CHECK(restaurant ~ '^[A-Za-z0-9_-]{1,100}$'),
 mapping text NOT NULL CHECK(mapping ~ '^[a-f0-9]{64}$'),active boolean NOT NULL,
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','running','published','limited','failed','hold')),
 next_due timestamptz NOT NULL DEFAULT '-infinity',
 PRIMARY KEY(account,revision,restaurant),UNIQUE(account,revision,restaurant,mapping),FOREIGN KEY(account,revision) REFERENCES wokker_iiko_kernel_lab.account(account,revision)
);
-- Exactly one active source mapping for a restaurant; historical inactive versions remain.
CREATE UNIQUE INDEX one_active_restaurant ON wokker_iiko_kernel_lab.plan(restaurant) WHERE active;
CREATE TABLE wokker_iiko_kernel_lab.snapshot(
 account uuid,revision uuid,restaurant text,mapping text NOT NULL,business_day date,generation bigint CHECK(generation BETWEEN 1 AND 2048),
 observed_at timestamptz NOT NULL,payload jsonb NOT NULL CHECK(jsonb_typeof(payload)='array'
 AND jsonb_array_length(payload) BETWEEN 1 AND 500 AND octet_length(payload::text)<=300000),
 digest text NOT NULL CHECK(digest ~ '^[a-f0-9]{64}
 PRIMARY KEY(account,revision,restaurant,business_day,generation),
 FOREIGN KEY(account,revision,restaurant,mapping) REFERENCES wokker_iiko_kernel_lab.plan(account,revision,restaurant,mapping)
);
CREATE TABLE wokker_iiko_kernel_lab.publication(
 account uuid,revision uuid,restaurant text,business_day date,generation bigint NOT NULL,observed_at timestamptz NOT NULL,
 PRIMARY KEY(account,revision,restaurant,business_day),
 FOREIGN KEY(account,revision,restaurant,business_day,generation)
 REFERENCES wokker_iiko_kernel_lab.snapshot(account,revision,restaurant,business_day,generation)
);
-- Internal Sales service only. End-user restaurant ACL stays in Sales backend.
-- No direct access to either the scheduler, role mapping or raw provider input.
CREATE VIEW wokker_iiko_kernel_lab.sales_current WITH(security_barrier=true) AS
 SELECT s.restaurant,s.business_day,s.generation,l.observed_at,s.payload,s.digest,
 CASE WHEN a.held OR p.state IN ('failed','limited','hold') OR
      (p.state='running' AND (a.claimed_at IS NULL OR a.claimed_at>clock_timestamp() OR clock_timestamp()-a.claimed_at>interval '90 seconds')) THEN 'stale'
      WHEN l.observed_at>clock_timestamp() OR clock_timestamp()-l.observed_at>interval '10 minutes' THEN 'stale'
      WHEN p.state='running' THEN 'refreshing' ELSE 'fresh' END AS freshness,
 s.account,s.revision,s.mapping
 FROM wokker_iiko_kernel_lab.publication l
 JOIN wokker_iiko_kernel_lab.snapshot s USING(account,revision,restaurant,business_day,generation)
 JOIN wokker_iiko_kernel_lab.plan p USING(account,revision,restaurant)
 JOIN wokker_iiko_kernel_lab.account a USING(account,revision)
 WHERE a.active AND p.active;
CREATE VIEW wokker_iiko_kernel_lab.sales_versions WITH(security_barrier=true) AS
 SELECT s.restaurant,s.business_day,s.generation,s.observed_at,s.digest,s.account,s.revision,p.mapping
 FROM wokker_iiko_kernel_lab.snapshot s
 JOIN wokker_iiko_kernel_lab.plan p USING(account,revision,restaurant)
 JOIN wokker_iiko_kernel_lab.account a USING(account,revision)
 WHERE a.active AND p.active;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_iiko_kernel_lab FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_iiko_kernel_lab TO wokker_iiko_kernel_writer,wokker_iiko_kernel_sales;
GRANT SELECT ON wokker_iiko_kernel_lab.account,wokker_iiko_kernel_lab.plan,wokker_iiko_kernel_lab.snapshot,wokker_iiko_kernel_lab.publication TO wokker_iiko_kernel_writer;
GRANT UPDATE(owner,claimed_at,held,not_before,logical_bytes,version_count) ON wokker_iiko_kernel_lab.account TO wokker_iiko_kernel_writer;
GRANT UPDATE(state,next_due) ON wokker_iiko_kernel_lab.plan TO wokker_iiko_kernel_writer;
GRANT INSERT ON wokker_iiko_kernel_lab.snapshot,wokker_iiko_kernel_lab.publication TO wokker_iiko_kernel_writer;
GRANT UPDATE(generation,observed_at) ON wokker_iiko_kernel_lab.publication TO wokker_iiko_kernel_writer;
GRANT SELECT ON wokker_iiko_kernel_lab.sales_current,wokker_iiko_kernel_lab.sales_versions TO wokker_iiko_kernel_sales;
RESET ROLE;
),
 canonical_bytes integer NOT NULL CHECK(canonical_bytes BETWEEN 1 AND 256000),
 PRIMARY KEY(account,revision,restaurant,business_day,generation),
 FOREIGN KEY(account,revision,restaurant,mapping) REFERENCES wokker_iiko_kernel_lab.plan(account,revision,restaurant,mapping)
);
CREATE TABLE wokker_iiko_kernel_lab.publication(
 account uuid,revision uuid,restaurant text,business_day date,generation bigint NOT NULL,observed_at timestamptz NOT NULL,
 PRIMARY KEY(account,revision,restaurant,business_day),
 FOREIGN KEY(account,revision,restaurant,business_day,generation)
 REFERENCES wokker_iiko_kernel_lab.snapshot(account,revision,restaurant,business_day,generation)
);
-- Internal Sales service only. End-user restaurant ACL stays in Sales backend.
-- No direct access to either the scheduler, role mapping or raw provider input.
CREATE VIEW wokker_iiko_kernel_lab.sales_current WITH(security_barrier=true) AS
 SELECT s.restaurant,s.business_day,s.generation,l.observed_at,s.payload,s.digest,
 CASE WHEN a.held OR p.state IN ('failed','limited','hold') OR
      (p.state='running' AND (a.claimed_at IS NULL OR a.claimed_at>clock_timestamp() OR clock_timestamp()-a.claimed_at>interval '90 seconds')) THEN 'stale'
      WHEN l.observed_at>clock_timestamp() OR clock_timestamp()-l.observed_at>interval '10 minutes' THEN 'stale'
      WHEN p.state='running' THEN 'refreshing' ELSE 'fresh' END AS freshness,
 s.account,s.revision,s.mapping
 FROM wokker_iiko_kernel_lab.publication l
 JOIN wokker_iiko_kernel_lab.snapshot s USING(account,revision,restaurant,business_day,generation)
 JOIN wokker_iiko_kernel_lab.plan p USING(account,revision,restaurant)
 JOIN wokker_iiko_kernel_lab.account a USING(account,revision)
 WHERE a.active AND p.active;
CREATE VIEW wokker_iiko_kernel_lab.sales_versions WITH(security_barrier=true) AS
 SELECT s.restaurant,s.business_day,s.generation,s.observed_at,s.digest,s.account,s.revision,p.mapping
 FROM wokker_iiko_kernel_lab.snapshot s
 JOIN wokker_iiko_kernel_lab.plan p USING(account,revision,restaurant)
 JOIN wokker_iiko_kernel_lab.account a USING(account,revision)
 WHERE a.active AND p.active;
REVOKE ALL ON ALL TABLES IN SCHEMA wokker_iiko_kernel_lab FROM PUBLIC;
GRANT USAGE ON SCHEMA wokker_iiko_kernel_lab TO wokker_iiko_kernel_writer,wokker_iiko_kernel_sales;
GRANT SELECT ON wokker_iiko_kernel_lab.account,wokker_iiko_kernel_lab.plan,wokker_iiko_kernel_lab.snapshot,wokker_iiko_kernel_lab.publication TO wokker_iiko_kernel_writer;
GRANT UPDATE(owner,claimed_at,held,not_before,logical_bytes,version_count) ON wokker_iiko_kernel_lab.account TO wokker_iiko_kernel_writer;
GRANT UPDATE(state,next_due) ON wokker_iiko_kernel_lab.plan TO wokker_iiko_kernel_writer;
GRANT INSERT ON wokker_iiko_kernel_lab.snapshot,wokker_iiko_kernel_lab.publication TO wokker_iiko_kernel_writer;
GRANT UPDATE(generation,observed_at) ON wokker_iiko_kernel_lab.publication TO wokker_iiko_kernel_writer;
GRANT SELECT ON wokker_iiko_kernel_lab.sales_current,wokker_iiko_kernel_lab.sales_versions TO wokker_iiko_kernel_sales;
RESET ROLE;
