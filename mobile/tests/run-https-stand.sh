#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
fixture=$(mktemp -d)
stand_pid=''
cleanup() {
  if [[ -n "$stand_pid" ]]; then
    kill "$stand_pid" 2>/dev/null || true
    wait "$stand_pid" 2>/dev/null || true
  fi
  rm -rf -- "$fixture"
}
trap cleanup EXIT
export MOBILE_STAND_PYTHON="${MOBILE_STAND_PYTHON:-python3}"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -sha256   -subj '/CN=WOKKER Mobile transport test only' -addext 'subjectAltName=IP:127.0.0.1'   -keyout "$fixture/test.key" -out "$fixture/test.pem" 2>/dev/null
"$MOBILE_STAND_PYTHON" tests/https_stand.py "$fixture/test.key" "$fixture/test.pem" "$fixture/ready.json" >"$fixture/stand.log" 2>&1 &
stand_pid=$!
for _ in {1..100}; do
  [[ ! -s "$fixture/ready.json" ]] || break
  kill -0 "$stand_pid" 2>/dev/null || break
  sleep 0.2
done
if [[ ! -s "$fixture/ready.json" ]]; then
  cat "$fixture/stand.log" >&2
  exit 1
fi
if ! NODE_EXTRA_CA_CERTS="$fixture/test.pem" MOBILE_STAND_READY="$fixture/ready.json"   node --test --test-isolation=none tests/transport.stand.mts; then
  cat "$fixture/stand.log" >&2
  exit 1
fi
