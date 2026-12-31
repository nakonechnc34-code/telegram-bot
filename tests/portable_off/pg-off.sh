#!/bin/sh
# Refuse to run the upstream entrypoint against any pre-existing cluster.
set -eu
test "$PGDATA" = /var/lib/postgresql/data
test "$(stat -f -c %T "$PGDATA")" = tmpfs
test -z "$(ls -A "$PGDATA")"
test "$PG_MAJOR" = 17
test "$POSTGRES_DB" = wokker_iiko_kernel_fixture
test "$POSTGRES_USER" = fixture_admin
test "$POSTGRES_PASSWORD_FILE" = /keys/admin
test "$(ls /sys/class/net)" = lo
test ! -s /etc/resolv.conf
test "$1" = postgres
exec docker-entrypoint.sh "$@" -c listen_addresses=
