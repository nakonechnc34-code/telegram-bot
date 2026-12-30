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
d exec -T -e PGPASSWORD=local_fixture_only db psql -U fixture_admin -d wokker_iiko_kernel_fixture -v ON_ERROR_STOP=1 \
    -c "UPDATE wokker_iiko_kernel_lab.account SET held=true WHERE account=(SELECT account FROM fixture_pin WHERE restaurant='f01')"
d exec -T portal touch /tmp/stale
test "$(docker wait "$portal")" = 0
test "$(d ps -q db)" = "$db"
