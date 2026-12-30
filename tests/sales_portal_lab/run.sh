#!/usr/bin/env bash
# Run from repository root with Docker's local socket. Disposable project only.
set -euo pipefail
test "${SALES_LAB:-}" = 1 || { echo SALES_LAB_OFF; exit 0; }
test -z "${DOCKER_CONTEXT:-}"
test "${DOCKER_HOST:-unix:///var/run/docker.sock}" = unix:///var/run/docker.sock
lab=tests/sales_portal_lab
bash "$lab/stage.sh"
export COMPOSE_PROJECT_NAME="sales-portal-$(python3 -c 'import secrets; print(secrets.token_hex(8))')"
d() { docker compose --env-file /dev/null --profile synthetic -f "$lab/compose.yml" "$@"; }
cleanup() {
  d down -v --timeout 5
  docker image rm "$COMPOSE_PROJECT_NAME-sales" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker build --secret id=proxy_ca,src=/etc/ssl/certs/ca-certificates.crt \
  -f "$lab/Dockerfile" -t "$COMPOSE_PROJECT_NAME-sales" . -q
d up -d --wait db
d run --rm --no-deps -T seed
# Keep both upstream PG17 database gates: #914 seeds its own DB; #927
# installs unchanged and under its restricted owner in this disconnected clone.
pg() {
    d exec -T -e PGPASSWORD=local_fixture_only db psql -X -v ON_ERROR_STOP=1 -U fixture_admin -d wokker_sales_fence_lab "$@"
}
d exec -T -e PGPASSWORD=local_fixture_only db createdb -U fixture_admin -T wokker_iiko_kernel_fixture wokker_sales_fence_lab
cat "$lab/projection-setup.sql" "$lab/pinned/history-fence.sql" "$lab/projection-grants.sql" | pg
d run --rm --no-deps -T projection
d up -d --wait sales
d up -d portal
portal=$(d ps -q portal)
db=$(d ps -q db)
trap 'd logs portal sales || true; cleanup' EXIT
wait_for() {
  for _ in {1..540}; do
    test "$(docker inspect -f '{{.State.Running}}' "$portal")" = true || return 1
    if docker exec "$portal" test -e "/tmp/$1"; then return; fi
    sleep 1
  done
  return 1
}
wait_for ready
d exec -T portal cat /tmp/screens.json > "$lab/pinned/screens.json"
d stop sales
d exec -T portal touch /tmp/stopped
wait_for checked
d up -d --wait --no-deps sales
d exec -T portal touch /tmp/restarted
wait_for measured
# Matched first-request samples: restart the actual process before each arm, no warmup.
for kind in mobile week; do
  for i in {0..3}; do
    case $((i%4)) in 0|3) arm=raw;; *) arm=projection;; esac
    wait_for "cold_request_${kind}_$i"
    SALES_COLD_ARM=$arm d up -d --force-recreate --wait --no-deps sales
    d exec -T portal touch "/tmp/cold_ready_${kind}_$i"
  done
done
wait_for cold_done
d up -d --force-recreate --wait --no-deps sales
d exec -T portal touch /tmp/projection_back
# Move one bucket from an older restaurant/day to another; both exact
# point/day revisions must be changed, without poisoning 7/30-day windows.
wait_for before_move
moved_id=$(pg -Atc "SELECT min(id) FROM sales_records WHERE restaurant_key='f01' AND sale_date=current_date-100")
[[ "$moved_id" =~ ^[0-9]+$ ]]
pg -c "UPDATE sales_records SET restaurant_key='f02',sale_date=current_date-101 WHERE id=$moved_id"
d exec -T portal touch /tmp/moved
wait_for move_held
if detail=$(d run --rm --no-deps -T projection python tests/sales_portal_lab/projection.py --quarter-only 2>&1); then
  echo 'Moved bucket produced an unsafe projection'; exit 1
fi
grep -Fq 'ValueError: HOLD incomplete source' <<<"$detail" || { echo "$detail"; exit 1; }
pg -c "UPDATE sales_records SET restaurant_key='f01',sale_date=current_date-100 WHERE id=$moved_id"
d run --rm --no-deps -T projection python tests/sales_portal_lab/projection.py --quarter-only
d exec -T portal touch /tmp/move_restored
wait_for before_edit
pg -c "UPDATE sales_records SET total_amount=total_amount+77 WHERE id=(SELECT min(id) FROM sales_records WHERE restaurant_key='f01' AND sale_date=current_date-9)"
d exec -T portal touch /tmp/revision_changed
wait_for refused_old
d run --rm --no-deps -T projection python tests/sales_portal_lab/projection.py --corrected-f01
d exec -T portal touch /tmp/rebuilt
wait_for result_changed
reject_build() {
  local detail
  if detail=$(d run --rm --no-deps -T projection python tests/sales_portal_lab/projection.py --week-only 2>&1); then
    echo 'Unqualified fixture data was published'; exit 1
  fi
  grep -Fq "ValueError: HOLD $1" <<<"$detail" || { echo "$detail"; return 1; }
  printf 'HOLD_CONFIRMED %s\n' "$1"
}
todayrow="id=(SELECT min(id) FROM sales_records WHERE restaurant_key='f01' AND sale_date=current_date)"
pg -c "UPDATE sales_records SET total_amount=total_amount+1 WHERE $todayrow"
reject_build 'source disagreement'
pg -c "UPDATE sales_records SET total_amount=total_amount-1 WHERE $todayrow"
pg -c "UPDATE sales_records SET extra_data=extra_data-'check_count' WHERE restaurant_key='f01' AND sale_date=current_date-2"
reject_build 'incomplete source'
pg -c "DELETE FROM sales_records WHERE restaurant_key='f01' AND sale_date=current_date-2"
reject_build 'incomplete source'
d exec -T portal touch /tmp/missing_day
wait_for history_done
d exec -T -e PGPASSWORD=local_fixture_only db psql -U fixture_admin -d wokker_sales_fence_lab -v ON_ERROR_STOP=1 \
    -c "UPDATE wokker_iiko_kernel_lab.account SET held=true WHERE account=(SELECT account FROM fixture_pin WHERE restaurant='f01')"
d exec -T portal touch /tmp/stale
wait_for before_revoke
pg -c "UPDATE users SET permissions=jsonb_set(permissions,'{sales_access}','false'::jsonb) WHERE user_id=20"
d exec -T portal touch /tmp/rights_revoked
test "$(docker wait "$portal")" = 0
test "$(d ps -q db)" = "$db"
