#!/bin/sh
# Passed by stdin to an unprivileged PostgreSQL 17 container with no network/mounts.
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
createdb sales_copy_contract_fixture
export PGDATABASE=sales_copy_contract_fixture
psql -qXv ON_ERROR_STOP=1 -f /tmp/schema.sql >/dev/null
export PGUSER=scoped_reader
expect() { [ "$(psql -qXAtv ON_ERROR_STOP=1 -c "$1")" = "$2" ]; }
deny() {
  # Verify ACL, not merely a default read-only transaction or nonexistent object.
  if err=$(psql -Xqv ON_ERROR_STOP=1 -v VERBOSITY=verbose -c "SET default_transaction_read_only=off" -c "$1" 2>&1); then exit 1; fi
  case "$err" in *42501*) ;; *) exit 1;; esac
}
expect 'SHOW default_transaction_read_only' on
expect 'SELECT scope_key,day,amount FROM bounded.visible_daily' 'own|2001-01-01|120'
expect "SELECT count(*) FROM bounded.visible_daily WHERE scope_key='foreign'" 0
deny 'SELECT * FROM bounded.daily'
deny 'SELECT * FROM bounded.grants'
deny 'UPDATE bounded.daily SET amount=0'
deny "INSERT INTO bounded.grants VALUES ('scoped_reader','foreign')"
deny 'SET ROLE projection_owner'
deny 'CREATE TABLE public.bad(n int)'
deny 'CREATE TEMP TABLE bad(n int)'
echo SCOPE_OK
