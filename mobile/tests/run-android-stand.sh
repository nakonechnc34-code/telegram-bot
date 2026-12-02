#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
apk="${1:?Pass a path to the APK}"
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

openssl req -x509 -newkey rsa:2048 -nodes -days 1 -sha256 \
  -subj '/CN=WOKKER Android stand only' -addext 'subjectAltName=IP:127.0.0.1' \
  -keyout "$fixture/test.key" -out "$fixture/test.pem" 2>/dev/null
python3 tests/https_stand.py "$fixture/test.key" "$fixture/test.pem" "$fixture/ready.json" 18443 >"$fixture/stand.log" 2>&1 &
stand_pid=$!
for _ in {1..100}; do
  [[ ! -s "$fixture/ready.json" ]] || break
  kill -0 "$stand_pid" 2>/dev/null || break
  sleep 0.2
done
if [[ ! -s "$fixture/ready.json" ]] || ! bash tests/android-smoke.sh "$apk" "$fixture/ready.json" "$fixture/test.pem"; then
  cat "$fixture/stand.log" >&2
  exit 1
fi
# Check server-side logout for both logins without exposing tokens or passwords.
python3 - "$fixture/ready.json" <<'PY'
import json
import sys
import psycopg2
with open(sys.argv[1]) as handle:
    login = json.load(handle)["account"]["login"]
with psycopg2.connect("postgresql://mobile_ci:mobile_ci_fixture@127.0.0.1:54329/wokker_mobile_test") as db:
    with db.cursor() as cursor:
        cursor.execute("""
            SELECT count(*), count(*) FILTER (WHERE revoked_at IS NOT NULL)
            FROM mobile_sessions JOIN users USING (user_id) WHERE login=%s
        """, (login,))
        assert cursor.fetchone() == (2, 2)
print("Both Android session families revoked on the server.")
PY
