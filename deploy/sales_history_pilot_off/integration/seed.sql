CREATE ROLE sales_history_export_reader LOGIN NOINHERIT PASSWORD '__EXPORT_KEY__';
CREATE ROLE sales_history_reader LOGIN NOINHERIT PASSWORD '__READER_KEY__';
CREATE ROLE sales_history_owner NOLOGIN;
CREATE ROLE pilot_auth LOGIN NOINHERIT PASSWORD '__AUTH_KEY__';
ALTER ROLE sales_history_reader SET default_transaction_read_only TO on;
CREATE DATABASE sales_history_export_fixture;
CREATE DATABASE sales_history_projection;
CREATE DATABASE sales_history_auth_fixture;
REVOKE ALL ON DATABASE postgres,template1,fixture_admin,sales_history_export_fixture,sales_history_projection,sales_history_auth_fixture FROM PUBLIC;
GRANT CONNECT ON DATABASE sales_history_export_fixture TO sales_history_export_reader;
GRANT CONNECT ON DATABASE sales_history_projection TO sales_history_reader;
GRANT CONNECT ON DATABASE sales_history_auth_fixture TO pilot_auth;
\connect sales_history_export_fixture
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE TABLE sales_records(restaurant_key text,sale_date date,total_amount numeric,employee_name text);
INSERT INTO sales_records VALUES ('own','2001-01-01',120.25,'fixture'),('own','2001-01-01',-20.15,'fixture'),('foreign','2001-01-01',700,'fixture'),('own','2001-01-02',999,'fixture');
GRANT USAGE ON SCHEMA public TO sales_history_export_reader;
GRANT SELECT(restaurant_key,sale_date,total_amount) ON sales_records TO sales_history_export_reader;
\connect sales_history_projection
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA pilot AUTHORIZATION sales_history_owner;
SET ROLE sales_history_owner;
CREATE TABLE pilot.snap(restaurant_key text,day date,turnover numeric,revision text,complete bool);
CREATE VIEW pilot.daily WITH (security_barrier=true) AS
 SELECT restaurant_key,day,turnover,revision,complete FROM pilot.snap
 WHERE restaurant_key='own' AND day='2001-01-01' AND SESSION_USER='sales_history_reader';
GRANT USAGE ON SCHEMA pilot TO sales_history_reader;
GRANT SELECT ON pilot.daily TO sales_history_reader;
RESET ROLE;
\connect sales_history_auth_fixture
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE TABLE users(user_id bigint PRIMARY KEY, login text, position text,
 is_super_admin bool, is_admin bool, is_fired bool, permissions jsonb);
INSERT INTO users VALUES (99,'owner','Owner',true,true,false,'{}'),(98,'tu','Территориальный управляющий',false,true,false,'{"sales_access":true}'),(97,'guest','тайный гость',false,false,false,'{}'),(96,'former','Owner',true,true,true,'{}');
CREATE TABLE web_sessions(token text PRIMARY KEY,user_id bigint,last_used_at timestamptz);
CREATE TABLE restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
INSERT INTO restaurants VALUES ('own','Own','open',98),('foreign','Foreign','open',NULL),('office','Офис','open',NULL),('closed','Closed','closed',NULL);
GRANT USAGE ON SCHEMA public TO pilot_auth;
GRANT SELECT ON users,restaurants,web_sessions TO pilot_auth;
GRANT UPDATE(last_used_at),DELETE ON web_sessions TO pilot_auth;
