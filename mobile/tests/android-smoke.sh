#!/usr/bin/env bash
set -euo pipefail

apk="${1:?Pass the APK path}"
fixture="${2:?Pass the isolated server fixture path}"
stand_certificate="${3:?Pass the public test certificate}"
app=ru.wokker.one.pilot
dump=$(mktemp)
trap 'rm -f -- "$dump"; adb reverse --remove tcp:18443 >/dev/null 2>&1 || true' EXIT

adb reverse tcp:18443 tcp:18443
adb install -r "$apk"
adb shell run-as "$app" mkdir -p no_backup
adb shell "run-as $app sh -c 'cat > no_backup/wokker-stand.pem'" < "$stand_certificate"
adb shell input keyevent 82
adb shell am start -W -n "$app/.MainActivity"

find_label() {
  local label="$1"
  for _ in {1..20}; do
    if adb shell uiautomator dump /data/local/tmp/wokker-one-ui.xml >/dev/null 2>&1 &&
        adb exec-out cat /data/local/tmp/wokker-one-ui.xml > "$dump"; then
      if python3 - "$dump" "$label" <<'PY'
import re
import sys
import xml.etree.ElementTree as ET

try:
    tree = ET.parse(sys.argv[1])
except ET.ParseError:
    raise SystemExit(1)
label = sys.argv[2]
nodes = list(tree.iter("node"))
if label.startswith("edit:"):
    editable = [node for node in nodes if node.get("class") == "android.widget.EditText" and node.get("enabled") == "true"]
    nodes = editable[int(label[-1]):int(label[-1]) + 1]
else:
    nodes = [node for node in nodes if label in (node.get("text"), node.get("content-desc"))]
for node in nodes:
    left, top, right, bottom = map(int, re.findall(r"\d+", node.attrib["bounds"]))
    if left < right and top < bottom:
        print((left + right) // 2, (top + bottom) // 2)
        break
else:
    raise SystemExit(1)
PY
      then
        return 0
      fi
    fi
    sleep 1
  done
  printf 'Label not found on Android: %s\n' "$label" >&2
  # Print only visible text that belongs to the test UI, never editable values.
  python3 - "$dump" <<'PYUI' >&2 || true
import sys
import xml.etree.ElementTree as ET
for node in ET.parse(sys.argv[1]).iter("node"):
    if node.get("class") not in ("android.widget.Button", "android.widget.TextView"):
        continue
    label = node.get("text", "")
    if label and not node.get("password") == "true":
        print(label)
PYUI
  return 1
}

tap_label() {
  local x y
  read -r x y < <(find_label "$1")
  adb shell input tap "$x" "$y"
}

sign_in() {
  tap_label 'edit:0'
  adb shell input text "$login"
  tap_label 'edit:1'
  adb shell input text "$password"
  adb shell input keyevent 4
  tap_label 'Войти'
  find_label 'Рабочее пространство' >/dev/null
  find_label 'Тестовый сотрудник' >/dev/null
  find_label 'CONTROL' >/dev/null
}

restart() {
  adb shell am force-stop "$app"
  adb shell am start -W -n "$app/.MainActivity"
}

read -r login password < <(python3 - "$fixture" <<'PYDATA'
import json
import sys
with open(sys.argv[1]) as stream:
    account = json.load(stream)["account"]
print(account["login"], account["password"])
PYDATA
)
sign_in
adb shell run-as "$app" cat shared_prefs/wokker_mobile_session.xml | python3 -c   'import sys; s=sys.stdin.read(); assert "encrypted_refresh" in s and "wmr_" not in s and "wma_" not in s'

tap_label 'Профиль'
find_label 'Супер-администратор' >/dev/null
adb shell input keyevent 4
find_label 'Рабочее пространство' >/dev/null

printf 'Valid HTTPS login and encrypted refresh verified. Testing offline restart.\n'
adb reverse --remove tcp:18443
restart
find_label 'Нет связи с сервером. Проверьте подключение и повторите попытку.' >/dev/null
adb reverse tcp:18443 tcp:18443
tap_label 'Повторить подключение'
find_label 'Тестовый сотрудник' >/dev/null
tap_label 'Выйти из аккаунта'
find_label 'Вы вышли из аккаунта.' >/dev/null
if adb shell run-as "$app" grep -q encrypted_refresh shared_prefs/wokker_mobile_session.xml; then
  printf 'Refresh entry remains after logout.\n' >&2
  exit 1
fi

restart
find_label 'Вход в WOKKER ONE' >/dev/null
sign_in
tap_label 'Выйти из аккаунта'
find_label 'Вы вышли из аккаунта.' >/dev/null
printf 'Verified native TLS login, encrypted refresh, offline restart, restore, logout and re-login.\n'
