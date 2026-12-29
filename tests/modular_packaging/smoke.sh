#!/usr/bin/env bash
# Synthetic only. Invoked with exact COMPOSE_FILE/COMPOSE_PROFILES in CI.
set -euo pipefail
test "${COMPOSE_FILE:-}" = tests/modular_packaging/compose.yml
test "${COMPOSE_PROFILES:-}" = fixture
test -n "${MODULAR_FIXTURE_DIR:-}"
d() { docker compose "$@"; }
req() {
  curl --noproxy '*' -sS --max-time 8 --cacert "$MODULAR_FIXTURE_DIR/ca.crt" \
    --resolve wokker-fixture.test:18443:127.0.0.1 "$@"
}
base=https://wokker-fixture.test:18443
cookie='Cookie: fixture_session=synthetic-only'
status() { req -o /dev/null -w '%{http_code}' "$@"; }
instance() { req -f -H "$cookie" "$base/fixture/$1" | python -c 'import json,sys; print(json.load(sys.stdin)["instance"])'; }
for i in {1..20}; do req -f "$base/readyz" >/dev/null 2>&1 && break; sleep 1; done
test "$(status "$base/fixture/core")" = 401
test "$(status "$base/fixture/sales")" = 401
test "$(status "$base/fixture/control")" = 401
test "$(status -H "$cookie" -H 'X-Fixture-Lane: sales' "$base/fixture/sales")" = 403
test "$(status -H "$cookie" "$base/read")" = 404
test "$(status -X POST -H "$cookie" "$base/fixture/control")" = 405
test "$(status -H 'Host: bad.invalid' "$base/readyz")" = 421
if curl --noproxy '*' -fsS --max-time 3 --cacert "$MODULAR_FIXTURE_DIR/ca.crt" https://127.0.0.1:18443/readyz 2>/dev/null; then exit 1; fi
for lane in core sales control; do
  req -f -H "$cookie" "$base/fixture/$lane" | python -c 'import json,sys; assert json.load(sys.stdin)["lane"]==sys.argv[1]' "$lane"
done
c="$(instance core)"; s="$(instance sales)"; a="$(instance control)"
# Reader peer cannot submit a Core read, and sees no other reader socket.
test "$(d exec -T sales curl -sS -o /dev/null -w '%{http_code}' --unix-socket /ipc/sales/reader.sock -X POST -H 'X-Fixture-Lane: sales' http://fixture-internal/read)" = 403
d exec -T sales test ! -e /ipc/control/reader.sock
d exec -T control test ! -e /ipc/sales/reader.sock
for lane in db core sales control; do
  test "$(docker inspect -f '{{len .HostConfig.PortBindings}}' "$(d ps -q "$lane")")" = 0
done
# Separate restarts. No Core/gateway restart, no automatic retry/fallback.
for lane in sales control; do
  if [ "$lane" = sales ]; then other=control; prev="$s"; keep="$a"; else other=sales; prev="$a"; keep="$(instance sales)"; fi
  d stop "$lane"
  test "$(status -H "$cookie" "$base/fixture/$lane")" = 503
  test "$(instance core)" = "$c"
  test "$(instance "$other")" = "$keep"
  d up -d --no-deps --no-build --wait --wait-timeout 90 "$lane"
  test "$(instance "$lane")" != "$prev"
  test "$(instance core)" = "$c"
  test "$(instance "$other")" = "$keep"
done
d stats --no-stream || true
echo MODULAR_PACKAGING_RESTART_ISOLATION_OK
