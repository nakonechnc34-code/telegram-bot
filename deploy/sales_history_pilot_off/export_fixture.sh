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
createdb sales_history_export_fixture
export PGDATABASE=sales_history_export_fixture
psql -Xqv ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE sales_history_export_reader LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE sales_history_export_reader SET default_transaction_read_only TO on;
REVOKE ALL ON DATABASE sales_history_export_fixture FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE sales_history_export_fixture TO sales_history_export_reader;
GRANT USAGE ON SCHEMA public TO sales_history_export_reader;
CREATE TABLE sales_records(restaurant_key text,sale_date date,total_amount numeric,employee_name text);
INSERT INTO sales_records VALUES ('own','2001-01-01',120.25,'fixture'),('own','2001-01-01',-20.15,'fixture'),('own','2001-01-01',0,'fixture'),('foreign','2001-01-01',700,'fixture'),('own','2001-01-02',999,'fixture'),('zero','2001-01-01',0,'fixture'),('null','2001-01-01',NULL,'fixture');
GRANT SELECT(restaurant_key,sale_date,total_amount) ON sales_records TO sales_history_export_reader;
SQL
export PGUSER=sales_history_export_reader
result=$({ printf 'BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\nPREPARE ag(text,date) AS\n'; cat /tmp/query.sql;
 printf "\nEXECUTE ag('own','2001-01-01');\nEXECUTE ag('zero','2001-01-01');\nEXECUTE ag('absent','2001-01-01');\nEXECUTE ag('null','2001-01-01');\nROLLBACK;\n"; } | psql -XqAtv ON_ERROR_STOP=1)
[ "$result" = '100.10|3|3
0|1|1
0|0|0
0|1|0' ]
deny() {
 if err=$(psql -Xqv ON_ERROR_STOP=1 -v VERBOSITY=verbose -c "SET default_transaction_read_only=off" -c "$1" 2>&1); then exit 1; fi
 case "$err" in *42501*) ;; *) exit 1;; esac
}
deny 'SELECT employee_name FROM public.sales_records'
deny 'UPDATE public.sales_records SET total_amount=0'
echo EXPORT_QUERY_PARITY_OK
