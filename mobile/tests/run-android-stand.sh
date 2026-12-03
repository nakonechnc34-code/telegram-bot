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

python3 - "$fixture" <<'PYMEDIA'
from pathlib import Path
import os
import sys
from PIL import Image, ImageDraw

directory = Path(sys.argv[1])
photo = Image.new('RGB', (480, 320), '#e3d5bb')
ImageDraw.Draw(photo).text((40, 35), 'SYNTHETIC AUDIT PHOTO', fill='black')
photo.save(directory / 'audit-photo.png')
receipt = Image.frombytes('RGB', (400, 900), os.urandom(400 * 900 * 3))
draw = ImageDraw.Draw(receipt)
draw.rectangle((0, 0, 399, 140), fill='white')
draw.text((50, 45), 'SYNTHETIC RECEIPT / TEST ONLY', fill='black')
receipt.save(directory / 'audit-receipt.png')
assert (directory / 'audit-receipt.png').stat().st_size > 512 * 1024
PYMEDIA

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
import io
import sys
import psycopg2
from PIL import Image
with open(sys.argv[1]) as handle:
    fixture = json.load(handle)
login = fixture["account"]["login"]
with psycopg2.connect("postgresql://mobile_ci:mobile_ci_fixture@127.0.0.1:54329/wokker_mobile_test") as db:
    with db.cursor() as cursor:
        cursor.execute("""
            SELECT count(*), count(*) FILTER (WHERE revoked_at IS NOT NULL)
            FROM mobile_sessions JOIN users USING (user_id) WHERE login=%s
        """, (login,))
        assert cursor.fetchone() == (2, 2)
        cursor.execute("""
            SELECT c.completed_at IS NOT NULL, c.score, c.answers->'0:0'->>'comment',
                (SELECT count(*) FROM control_check_photos WHERE check_id=c.id),
                (SELECT count(*) FROM control_check_receipts WHERE check_id=c.id),
                (SELECT count(*) FROM control_tasks WHERE check_id=c.id)
            FROM control_checks c JOIN control_template_versions v ON v.id=c.version_id
            JOIN users u ON u.user_id=c.self_started_by
            WHERE v.template_id=%s AND u.login=%s
        """, (fixture["audit_template"], login))
        assert cursor.fetchall() == [(True, 0, 'Изменение без сети и после конфликта', 1, 1, 1)]
        cursor.execute("""
            SELECT r.content FROM control_check_receipts r JOIN control_checks c ON c.id=r.check_id
            JOIN control_template_versions v ON v.id=c.version_id JOIN users u ON u.user_id=c.self_started_by
            WHERE v.template_id=%s AND u.login=%s
        """, (fixture["audit_template"], login))
        assert Image.open(io.BytesIO(cursor.fetchone()[0])).size == (400, 900)
print("Android audit published exactly once with the recovered comment, one photo, one receipt and one task. Both sessions revoked.")
PY
