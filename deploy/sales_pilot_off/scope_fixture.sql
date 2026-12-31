-- Disposable PG17 only. Not a migration. No parameters, real data or host socket.
DO $$ BEGIN
 IF current_database() <> 'sales_copy_contract_fixture' OR current_user <> 'fixture_owner'
 OR current_setting('server_version_num')::int / 10000 <> 17
 OR current_setting('listen_addresses') <> '' THEN
   RAISE EXCEPTION 'fixture refused';
 END IF;
END $$;
CREATE ROLE projection_owner NOLOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOINHERIT NOBYPASSRLS;
CREATE ROLE scoped_reader LOGIN NOSUPERUSER NOCREATEROLE NOCREATEDB NOINHERIT NOBYPASSRLS;
REVOKE ALL ON DATABASE sales_copy_contract_fixture FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE sales_copy_contract_fixture TO scoped_reader;
CREATE SCHEMA bounded AUTHORIZATION projection_owner;
SET ROLE projection_owner;
-- Snapshot contains only approved aggregate columns; never copy raw receipts/session rows.
CREATE TABLE bounded.daily(scope_key text NOT NULL, day date NOT NULL, amount numeric NOT NULL,
                          PRIMARY KEY(scope_key,day));
CREATE TABLE bounded.grants(principal name NOT NULL, scope_key text NOT NULL,
                            PRIMARY KEY(principal,scope_key));
INSERT INTO bounded.daily VALUES ('own','2001-01-01',120),('foreign','2001-01-01',240);
INSERT INTO bounded.grants VALUES ('scoped_reader','own');
CREATE VIEW bounded.visible_daily WITH (security_barrier=true) AS
 SELECT d.scope_key,d.day,d.amount FROM bounded.daily d JOIN bounded.grants g
 USING(scope_key) WHERE g.principal = SESSION_USER;
GRANT USAGE ON SCHEMA bounded TO scoped_reader;
GRANT SELECT ON bounded.visible_daily TO scoped_reader;
RESET ROLE;
ALTER ROLE scoped_reader SET default_transaction_read_only TO on;
