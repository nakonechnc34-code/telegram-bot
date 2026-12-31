#!/bin/sh
# Separate, empty OFF installation only. Serving never initializes a cluster.
set -eu
umask 077
db=wokker_iiko_qualification
sock=/var/run/postgresql
test "$(id -u)" = 999
test "$PGDATA" = /var/lib/postgresql/data
test "$#" = 1
mode=$1
set -- -D "$PGDATA" -c listen_addresses= -c hba_file=/opt/gate/pg_hba.conf \
    -c ident_file=/opt/gate/pg_ident.conf -c max_connections=20 -c shared_buffers=64MB \
    -c fsync=on -c full_page_writes=on -c synchronous_commit=on -c log_min_error_statement=panic
case "$mode" in
    install-off)
        test -z "$(ls -A "$PGDATA")"
        initdb -D "$PGDATA" --data-checksums --auth-local=peer --auth-host=reject --no-locale -E UTF8 >/dev/null
        # The temporary server is accessible only inside this installer.
        mkdir -m 700 /tmp/bootstrap
        pg_ctl -D "$PGDATA" -o "$* -k /tmp/bootstrap" -w start >/dev/null
        trap 'pg_ctl -D "$PGDATA" -m fast -w stop >/dev/null' EXIT
        createdb -h /tmp/bootstrap "$db"
        psql -X -h /tmp/bootstrap -d "$db" -v ON_ERROR_STOP=1 -1 -f - <<'SQL'
CREATE ROLE wokker_iiko_gate_owner NOLOGIN NOINHERIT;
CREATE ROLE wokker_iiko_gate_runtime LOGIN NOINHERIT;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON DATABASE wokker_iiko_qualification FROM PUBLIC;
GRANT CONNECT ON DATABASE wokker_iiko_qualification TO wokker_iiko_gate_runtime;
\i /opt/gate/gate.sql
SQL
        pg_ctl -D "$PGDATA" -m fast -w stop >/dev/null
        trap - EXIT
        echo 'wokker-iiko-off-v1' >"$PGDATA/.gate-installed"
        ;;
    serve)
        test "$(cat "$PGDATA/PG_VERSION")" = 17
        test "$(cat "$PGDATA/.gate-installed")" = wokker-iiko-off-v1
        chmod 0755 "$sock"
        exec postgres "$@" -k "$sock" -c unix_socket_permissions=0770 -c unix_socket_group=iikosocket
        ;;
    *) exit 78 ;;
esac
