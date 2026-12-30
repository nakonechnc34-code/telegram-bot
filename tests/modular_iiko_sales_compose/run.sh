#!/usr/bin/env bash
# Exactly one disposable CI project; never a host or production install.
set -Eeuo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${GITHUB_RUN_ID:-}" -gt 0
test "${GITHUB_RUN_ATTEMPT:-}" -gt 0
test -z "${DOCKER_HOST:-}" && test -z "${DOCKER_CONTEXT:-}"
fixture=tests/modular_iiko_sales_compose
work=$(mktemp -d "$RUNNER_TEMP/wokker-iiko-integrated.XXXXXXXX")
export IW_RUN_ID="wokker-iiko-integ-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
export COMPOSE_PROJECT_NAME="$IW_RUN_ID"
export COMPOSE_PROFILES=fixture
export IW_FIXTURE_DIR="$work/runtime"
export IW_FIXTURE_STAGE="$work/stage"
mkdir "$IW_FIXTURE_DIR" "$IW_FIXTURE_STAGE"
export IW_FIXTURE_CA_SHA256=unprepared
d() { docker compose --file "$fixture/compose.yml" "$@"; }
armed=0
cleanup() {
  rc=$?
  trap - EXIT INT TERM
  set +e
  if [ "$armed" = 1 ]; then
    d down -v --remove-orphans >/dev/null 2>&1
    down=$?
    if [ "$down" -ne 0 ] || [ -n "$(docker ps -aq --filter "label=com.docker.compose.project=$IW_RUN_ID")" ] || [ -n "$(docker volume ls -q --filter "label=com.docker.compose.project=$IW_RUN_ID")" ] || [ -n "$(docker network ls -q --filter "label=com.docker.compose.project=$IW_RUN_ID")" ]; then
      echo "OWNED_FIXTURE_CLEANUP_INCOMPLETE" >&2
      exit 1
    fi
  fi
  sudo rm -rf -- "$work"
  test ! -e "$work" || exit 1
  echo "OWNED_FIXTURE_CONTAINERS_VOLUME_FILES_CLEANED"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
test -z "$(docker ps -aq --filter "label=com.docker.compose.project=$IW_RUN_ID")"
test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$IW_RUN_ID")"
test -z "$(docker network ls -q --filter "label=com.docker.compose.project=$IW_RUN_ID")"
armed=1
bash "$fixture/stage.sh" "$IW_FIXTURE_STAGE"
umask 077
mkdir "$IW_FIXTURE_DIR/db-tls" "$IW_FIXTURE_DIR/edge-tls" "$IW_FIXTURE_DIR/sales-ipc"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=synthetic-modular-ca' -addext 'basicConstraints=critical,CA:TRUE' -keyout "$work/ca.key" -out "$IW_FIXTURE_DIR/ca.crt" >/dev/null 2>&1
for lane in db edge; do
  host=pg-fixture.wokker.test
  [ "$lane" = db ] || host=portal-fixture.wokker.test
  openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$host" -keyout "$IW_FIXTURE_DIR/$lane-tls/server.key" -out "$work/$lane.req" >/dev/null 2>&1
  printf 'basicConstraints=critical,CA:FALSE\nsubjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$host" > "$work/$lane.ext"
  openssl x509 -req -in "$work/$lane.req" -CA "$IW_FIXTURE_DIR/ca.crt" -CAkey "$work/ca.key" -CAcreateserial -days 1 -extfile "$work/$lane.ext" -out "$IW_FIXTURE_DIR/$lane-tls/server.crt" >/dev/null 2>&1
  openssl verify -CAfile "$IW_FIXTURE_DIR/ca.crt" -verify_hostname "$host" "$IW_FIXTURE_DIR/$lane-tls/server.crt" >/dev/null
done
cat > "$IW_FIXTURE_DIR/db-tls/pg_hba.conf" <<'HBA'
local all all trust
hostssl wokker_iiko_kernel_fixture wokker_iiko_kernel_writer,wokker_iiko_kernel_sales 0.0.0.0/0 scram-sha-256
host all all 0.0.0.0/0 reject
host all all ::/0 reject
HBA
chmod 755 "$IW_FIXTURE_DIR" "$IW_FIXTURE_DIR/db-tls" "$IW_FIXTURE_DIR/edge-tls"
chmod 444 "$IW_FIXTURE_DIR/ca.crt" "$IW_FIXTURE_DIR/db-tls/server.crt" "$IW_FIXTURE_DIR/edge-tls/server.crt" "$IW_FIXTURE_DIR/db-tls/pg_hba.conf"
sudo chown 999:999 "$IW_FIXTURE_DIR/db-tls/server.key"
sudo chown 10003:10003 "$IW_FIXTURE_DIR/edge-tls/server.key"
chmod 600 "$work/ca.key"
sudo chmod 600 "$IW_FIXTURE_DIR/db-tls/server.key" "$IW_FIXTURE_DIR/edge-tls/server.key"
sudo chown 10002:11002 "$IW_FIXTURE_DIR/sales-ipc"
sudo chmod 2750 "$IW_FIXTURE_DIR/sales-ipc"
export IW_FIXTURE_CA_SHA256=$(sha256sum "$IW_FIXTURE_DIR/ca.crt" | cut -d' ' -f1)
d config --format json | python3 "$fixture/check_config.py"
d build collector sales portal smoke
d up -d --wait --wait-timeout 120 db collector sales portal
for lane in db collector sales portal; do
  id=$(d ps -q "$lane")
  test -n "$id"
  test "$(docker inspect -f '{{len .HostConfig.PortBindings}}' "$id")" = 0
  test "$(docker inspect -f '{{.HostConfig.Privileged}}' "$id")" = false
  test "$(docker inspect -f '{{.HostConfig.Memory}}' "$id")" -gt 0
done
test "$(d exec -T db sh -c 'awk "/^Uid:/{print \$2}" /proc/1/status')" != 0
for n in collector_db sales_db entry; do
  test "$(docker network inspect -f '{{.Internal}}' "${IW_RUN_ID}_$n")" = true
done
collector_image=$(docker inspect -f '{{.Image}}' "$(d ps -q collector)")
opts=(--rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges --memory 128m --pids-limit 32)
test "$(docker run "${opts[@]}" "$collector_image" python -m scripts.modular_iiko_collector)" = COLLECTOR_OFF_NO_PROVIDER_NO_DATABASE
set +e
hold=$(docker run "${opts[@]}" -e WOKKER_MODULAR_IIKO_COLLECTOR_ENABLED=1 "$collector_image" python -m scripts.modular_iiko_collector)
rc=$?
set -e
test "$rc" = 78
test "$hold" = HOLD_COLLECTOR_REAL_CUTOVER_NOT_QUALIFIED
d exec -T sales python sales_fixture.py self-denied
d exec -T sales python -c 'import importlib.util,os; assert importlib.util.find_spec("utils.modular_iiko_collector") is None; assert importlib.util.find_spec("utils.iiko_sales") is None; assert not os.path.exists("/tmp/collector-fixture.sock")'
d exec -T collector test ! -e /ipc/sales/reader.sock
d exec -T portal python -c 'import importlib.util; assert importlib.util.find_spec("psycopg2") is None'
d exec -T sales python -c "from sales_fixture import reader; from fixture_common import query; assert query(reader,\"SELECT NOT has_table_privilege('wokker_iiko_kernel_lab.account','SELECT,INSERT,UPDATE,DELETE') AND NOT has_table_privilege('public.iiko_shared_fixture_attempt','SELECT,INSERT,UPDATE,DELETE') AND NOT has_database_privilege(current_database(),'CREATE,TEMP')\")==[(True,)]"
req() { d run --rm --no-deps -T smoke python smoke_client.py "$1"; }
ctl() { d exec -T collector python collector_fixture.py "$1"; }
sql() { d exec -T db psql -v ON_ERROR_STOP=1 -U fixture_admin -d wokker_iiko_kernel_fixture -qAtc "$1"; }
field() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
status() { req "$1" | field status; }
result() { ctl "$1" | field result; }
expire() { sql "UPDATE wokker_iiko_kernel_lab.account SET not_before='-infinity' WHERE account='11111111-2222-4333-8444-555555555555'; UPDATE wokker_iiko_kernel_lab.plan SET next_due='-infinity' WHERE restaurant='fixture_a';"; }
sales_assert() {
  req sales | python3 -c '
import json,sys
x=json.load(sys.stdin); assert x["status"]==200
body=x["body"]; s=body["sales"]
assert s["state"]=="qualified" and len(s["days"])==2
state,point,generation,total,portal,instance=sys.argv[1:]
assert body["portal_instance"]==portal
if instance!="-": assert body["instance"]==instance
for day in s["days"]:
 assert day["state"]==state and len(day["restaurants"])==1
 r=day["restaurants"][0]; assert r["restaurant"]=="fixture_a" and r["freshness"]==point
 if generation=="none":
  assert r["generation"] is None and r["live"] is None and r["last_good"] is None
  assert day["live"] is None and day["last_good"] is None
 else:
  assert r["generation"]==int(generation)
  assert r["last_good"]["turnover"]==total and r["last_good"]["checks"]==3 and r["last_good"]["discounts"]=="4.50"
  assert day["last_good"]["turnover"]==total
  if state=="fresh":
   assert r["live"]==r["last_good"] and day["live"]==day["last_good"]
   assert all(v["discounts"] is None for v in r["live"]["channels"])
  else:
   assert r["live"] is None and day["live"] is None and day["closed"] is None
print(body["instance"])
' "$@"
}
portal=$(req home | python3 -c 'import json,sys; print(json.load(sys.stdin)["body"]["portal_instance"])')
worker=$(ctl status | field instance)
test "$(status unauth)" = 401
test "$(status forged)" = 403
test "$(status direct)" = 404
test "$(status wrong_host)" = 403
sales=$(sales_assert incomplete unknown none 0 "$portal" -)
test "$(ctl status | field calls)" = 0
test "$(result ok)" = published
test "$(ctl status | field calls)" = 6
test "$(sql "SELECT count(*) FROM public.iiko_shared_fixture_attempt WHERE state='complete';")" = 6
sales_assert fresh fresh 1 123.40 "$portal" "$sales" >/dev/null
sales_assert fresh fresh 1 123.40 "$portal" "$sales" >/dev/null
test "$(ctl status | field calls)" = 6
# Stop/restart Sales only. Central portal still available; collector never re-enters.
d stop sales
test "$(status sales)" = 503
test "$(req home | python3 -c 'import json,sys; print(json.load(sys.stdin)["body"]["portal_instance"])')" = "$portal"
test "$(ctl status | field instance)" = "$worker"
test "$(ctl status | field calls)" = 6
d up -d --no-deps --no-build --wait --wait-timeout 60 sales
sales2=$(sales_assert fresh fresh 1 123.40 "$portal" -)
test "$sales2" != "$sales"
# Synthetic operator accelerates fixture-only due time; actual Kernel still owns claims.
expire
test "$(result ok)" = published
test "$(ctl status | field calls)" = 12
sales_assert fresh fresh 1 123.40 "$portal" "$sales2" >/dev/null
expire
test "$(result changed)" = published
test "$(ctl status | field calls)" = 18
sales_assert fresh fresh 2 150.00 "$portal" "$sales2" >/dev/null
test "$(sql "SELECT count(*) FROM wokker_iiko_kernel_lab.snapshot;")" = 4
# Actual refresh interrupted after durable shared admission and kernel claims.
expire
test "$(result pause)" = started
for i in {1..40}; do
  if [ "$(ctl status | field paused)" = True ]; then break; fi
  sleep .1
done
test "$(ctl status | field paused)" = True
test "$(ctl status | field calls)" = 19
test "$(sql "SELECT count(*) FROM public.iiko_shared_fixture_attempt WHERE state='claimed';")" = 1
sales_assert stale refreshing 2 150.00 "$portal" "$sales2" >/dev/null
d kill -s SIGKILL collector
test "$(status home)" = 200
sales_assert stale refreshing 2 150.00 "$portal" "$sales2" >/dev/null
d up -d --no-deps --no-build --wait --wait-timeout 60 collector
test "$(ctl status | field instance)" != "$worker"
test "$(ctl status | field calls)" = 0
test "$(result ok)" = busy
test "$(ctl status | field calls)" = 0
# Simulate expiry of only the existing synthetic claim without waiting 90s.
sql "UPDATE wokker_iiko_kernel_lab.account SET claimed_at=clock_timestamp()-interval '100 seconds' WHERE account='11111111-2222-4333-8444-555555555555';"
test "$(result ok)" = hold
test "$(ctl status | field calls)" = 0
sales_assert stale stale 2 150.00 "$portal" "$sales2" >/dev/null
test "$(sql "SELECT count(*) FROM public.iiko_shared_fixture_attempt WHERE state='complete';")" = 18
test "$(sql "SELECT count(*) FROM public.iiko_shared_fixture_attempt WHERE state='claimed';")" = 1
test "$(sql "SELECT count(*) FROM wokker_iiko_kernel_lab.snapshot;")" = 4
test "$(sql "SELECT held AND owner IS NOT NULL FROM wokker_iiko_kernel_lab.account;")" = t
echo "ACTUAL_PINNED_COLLECTOR_SALES_PG17_PRIVATE_RESTART_OK PHYSICAL_HTTP=19 ADMITTED_COMPLETE=18 UNCERTAIN=1 GENERATIONS=2 NO_REFRESH_REPLAY"
