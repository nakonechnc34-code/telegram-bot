set -eu
[ "$(id -un)" = postgres ]
umask 077
export PATH="/usr/lib/postgresql/17/bin:/usr/bin:/bin"
unset PGHOST PGHOSTADDR PGPORT PGDATABASE PGUSER PGSERVICE PGSERVICEFILE PGOPTIONS PGPASSFILE PGPASSWORD
d=$(mktemp -d)
export PGHOST="$d" PGPORT=26532 PGUSER=fixture_owner PGDATABASE=postgres
initdb --no-locale -D "$d/data" -U fixture_owner --auth-local=trust --auth-host=reject >/dev/null
pg_ctl -D "$d/data" -l "$d/log" -o "-h '' -k $d -p 26532 -c unix_socket_permissions=0700" -w start >/dev/null
trap 'pg_ctl -D "$d/data" -m fast -w stop >/dev/null' EXIT
createdb sales_history_projection
export PGDATABASE=sales_history_projection
psql -Xqv ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE sales_history_owner NOLOGIN;
CREATE ROLE sales_history_reader LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE sales_history_reader SET default_transaction_read_only TO on;
REVOKE ALL ON DATABASE sales_history_projection FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres,template1 FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE sales_history_projection TO sales_history_reader;
CREATE SCHEMA pilot AUTHORIZATION sales_history_owner;
SET ROLE sales_history_owner;
CREATE TABLE pilot.snap(restaurant_key text,day date,turnover numeric,revision text,complete bool);
INSERT INTO pilot.snap VALUES ('own','2001-01-01',120,repeat('a',64),true),('foreign','2001-01-01',240,repeat('a',64),true),('own','2001-01-02',999,repeat('a',64),true);
CREATE VIEW pilot.daily WITH (security_barrier=true) AS
 SELECT restaurant_key,day,turnover,revision,complete FROM pilot.snap
 WHERE restaurant_key='own' AND day='2001-01-01' AND SESSION_USER='sales_history_reader';
GRANT USAGE ON SCHEMA pilot TO sales_history_reader;
GRANT SELECT ON pilot.daily TO sales_history_reader;
RESET ROLE;
SQL
owner() { psql -Xqv ON_ERROR_STOP=1 -c "$1" >/dev/null; }
attest() { [ "$(PGUSER=sales_history_reader psql -XqAtv ON_ERROR_STOP=1 -f /tmp/attest.sql)" = "$1" ]; }
attest t
[ "$(PGUSER=sales_history_reader psql -XqAtv ON_ERROR_STOP=1 -c 'SELECT turnover FROM pilot.daily')" = "120" ]
[ "$(PGUSER=sales_history_reader psql -XqAtv ON_ERROR_STOP=1 -c "SELECT COUNT(*) FROM pilot.daily WHERE restaurant_key='foreign' OR day='2001-01-02'")" = 0 ]
deny() {
 if err=$(PGUSER=sales_history_reader psql -Xqv ON_ERROR_STOP=1 -v VERBOSITY=verbose -c "SET default_transaction_read_only=off" -c "$1" 2>&1); then exit 1; fi
 case "$err" in *42501*) ;; *) exit 1;; esac
}
deny 'SELECT * FROM pilot.snap'
deny 'UPDATE pilot.snap SET turnover=0'
deny 'CREATE TEMP TABLE bad(n int)'
deny 'SET ROLE sales_history_owner'
if PGUSER=sales_history_reader PGDATABASE=postgres psql -XqAtc 'SELECT 1' >/dev/null 2>&1; then exit 1; fi
owner 'GRANT SELECT(turnover) ON pilot.snap TO sales_history_reader'; attest f
owner 'REVOKE SELECT(turnover) ON pilot.snap FROM sales_history_reader'; attest t
owner 'GRANT TEMP ON DATABASE sales_history_projection TO sales_history_reader'; attest f
owner 'REVOKE TEMP ON DATABASE sales_history_projection FROM sales_history_reader'; attest t
owner 'GRANT sales_history_owner TO sales_history_reader'; attest f
owner 'REVOKE sales_history_owner FROM sales_history_reader'; attest t
owner 'CREATE FUNCTION pilot.bad() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$'; attest f
owner 'REVOKE EXECUTE ON FUNCTION pilot.bad() FROM PUBLIC'; attest t
owner "ALTER ROLE sales_history_reader SET default_transaction_read_only TO off"; attest f
owner "ALTER ROLE sales_history_reader SET default_transaction_read_only TO on"; attest t
owner 'ALTER VIEW pilot.daily SET (security_barrier=false)'; attest f
owner 'ALTER VIEW pilot.daily SET (security_barrier=true)'; attest t
echo HISTORY_ACL_OK
