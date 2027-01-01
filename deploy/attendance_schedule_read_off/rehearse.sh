#!/usr/bin/env bash
# Synthetic only. A new private Unix-socket cluster, no external DB configuration.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
f=deploy/attendance_schedule_read_off
[[ $(id -u) != 0 ]]
[[ $# == 0 || ( $# == 1 && $1 == --containers ) ]]
for var in ${!PG@} ${!WOKKER_@}; do unset "$var"; done
unset DATABASE_URL PYTHONOPTIMIZE
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1
export PYTHONPATH="$PWD:$PWD/deploy/closed_portal_owner_off:$PWD/$f${WKR_BROWSER_LIB:+:$WKR_BROWSER_LIB}"
work=$(mktemp -d /tmp/wk-original.XXXXXXXX)
cleanup() {
  if [[ -f $work/ids ]]; then
    while read -r container; do docker rm -f "$container" >/dev/null || true; done < "$work/ids"
  fi
  if [[ -s $work/database ]]; then
    docker stop "$(cat "$work/database")" >/dev/null || true
    docker rm -f "$(cat "$work/database")" >/dev/null
  fi
  if [[ -f $work/pg/postmaster.pid ]]; then pg_ctl -D "$work/pg" -m fast -w stop; fi
  [[ $work == /tmp/wk-original.???????? ]] && rm -rf -- "$work"
}
trap cleanup EXIT
mkdir "$work/pgsocket"
export PGHOST="$work/pgsocket" PGUSER=fixture_admin PGPORT=55717 PGDATABASE=wk_read_test
openssl rand -hex 32 > "$work/admin"
export PGPASSWORD
PGPASSWORD=$(cat "$work/admin")
sql() { psql -X -v ON_ERROR_STOP=1 -qAt "$@"; }
if [[ ${1:-} == --containers ]]; then
  # Exact PG17.12 from the native employee fixture. Socket is under a 0700 parent.
  image=postgres:17@sha256:00bac32e99d4924150fa2a55aa5ae7ef0cea493b04f9484af55219ca20152a57
  docker run -d --network none --tmpfs /data:rw,noexec,nosuid,size=256m \
    -v "$PGHOST:/sock" -v "$work/admin:/seed:ro" --entrypoint sh "$image" -ec '
    chown postgres:postgres /data /sock
    chmod 700 /data
    chmod 755 /sock
    cp /seed /data.seed && chown postgres:postgres /data.seed && chmod 600 /data.seed
    gosu postgres initdb -D /data -U fixture_admin -E UTF8 --locale=C.UTF-8 -A scram-sha-256 --pwfile=/data.seed >/dev/null
    exec gosu postgres postgres -D /data -c port=55717 -c listen_addresses= -c unix_socket_directories=/sock -c timezone=Europe/Moscow
  ' > "$work/database"
  data_directory=/data
  for _ in {1..60}; do if pg_isready -q -d postgres; then break; fi; sleep 1; done
else
  data_directory=$work/pg
  initdb -D "$work/pg" -E UTF8 --locale=C.UTF-8 -U fixture_admin -A scram-sha-256 --pwfile="$work/admin" > /dev/null
  pg_ctl -D "$work/pg" -l "$work/log" -o "-c listen_addresses='' -p 55717 -k $PGHOST -c timezone=Europe/Moscow" -w start
fi
[[ $(sql -d postgres -c "show data_directory") == "$data_directory" ]]
sql -d postgres -f tests/native_employee_auth_off/fixture.sql
openssl rand -hex 32 > "$work/login"
openssl rand -hex 32 > "$work/session"
sql -d postgres <<SQL
ALTER ROLE fixture_employee_login PASSWORD '$(cat "$work/login")';
ALTER ROLE fixture_employee_session PASSWORD '$(cat "$work/session")';
CREATE DATABASE wk_read_test;
SQL
sql -f "$f/fixture.sql"
preflight() {
  sql -f "$f/catalog_preflight.sql" | python -c '
import sys, json
d = json.load(sys.stdin)
assert d["mode"]=="CATALOG_ONLY_HOLD" and d["pg_major"]==17 and d["missing"]==0
assert d["existing_roles"]==2*int(sys.argv[1]) and d["existing_namespaces"]==int(sys.argv[1])
assert any(c["rls"] for c in d["columns"]) and not any(c["public_read"] for c in d["columns"])
print("PG17 catalog-only HOLD", len(d["columns"]), "columns, isolated schemas", sys.argv[1])
' "$1"
}
preflight 0
sql -f "$f/nologin.sql"
preflight 2
if sql -f "$f/nologin.sql" 2>"$work/duplicate"; then exit 1; fi
grep -q wk_times_reader "$work/duplicate"
sql -f "$f/rollback.sql"
preflight 0
sql -f "$f/nologin.sql"
for module in time schedule; do
  schema=wk_times
  if [[ $module == schedule ]]; then schema=wk_shifts; fi
  folder=$work/$module
  mkdir "$folder"
  openssl rand -hex 32 > "$folder/test_password"
  openssl rand 32 > "$folder/test_key"
  sql <<SQL
CREATE ROLE test_$schema LOGIN NOINHERIT PASSWORD '$(cat "$folder/test_password")';
GRANT ${schema}_reader TO test_$schema;
SQL
done
if [[ ${1:-} == --containers ]]; then bash "$f/containers.sh" "$work"; fi
python "$f/rehearse.py" "$work" "$@"
if [[ -f $work/ids ]]; then
  while read -r container; do docker rm -f "$container" >/dev/null; done < "$work/ids"
  : > "$work/ids"
fi
sql -c 'DROP ROLE test_wk_times,test_wk_shifts'
sql -f "$f/rollback.sql"
preflight 0
[[ $(sql -c "SELECT count(*) FROM users") == 6 ]]
echo "Rollback OK, fixture preserved"
