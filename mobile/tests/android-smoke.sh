#!/usr/bin/env bash
set -euo pipefail

apk="${1:?Pass the APK path}"
fixture="${2:?Pass the isolated server fixture path}"
stand_certificate="${3:?Pass the public test certificate}"
app=ru.wokker.one.pilot
dump=$(mktemp)
debug_port=''
cleanup() {
  rm -f -- "$dump"
  if [[ -n "$debug_port" ]]; then adb forward --remove "tcp:$debug_port" >/dev/null 2>&1 || true; fi
  adb reverse --remove tcp:18443 >/dev/null 2>&1 || true
}
trap cleanup EXIT

adb reverse tcp:18443 tcp:18443
adb install -r "$apk"
adb shell run-as "$app" mkdir -p no_backup
adb shell "run-as $app sh -c 'cat > no_backup/wokker-stand.pem'" < "$stand_certificate"
adb shell input keyevent 82
adb shell am start -W -n "$app/.MainActivity"

find_label() {
  local label="$1"
  local attempt
  for attempt in {1..20}; do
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
    def normalized(value):
        return " ".join((value or "").split())
    nodes = [node for node in nodes if any(
        label == normalized(node.get(attribute)) for attribute in ("text", "content-desc")
    )]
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
    case "$label" in
      'Версия приложения 0.3.0'|'Тёмная')
        if [[ "$attempt" == 3 ]]; then scroll_to_bottom; fi
        ;;
    esac
    sleep 1
  done
  printf 'Label not found on Android: %s\n' "$label" >&2
  if [[ -n "${WOKKER_SCREENSHOTS_DIR:-}" && "$label" != edit:* ]]; then screenshot failure; fi
  # Print only visible text that belongs to the test UI, never editable values.
  python3 - "$dump" <<'PYUI' >&2 || true
import sys
import xml.etree.ElementTree as ET
for node in ET.parse(sys.argv[1]).iter("node"):
    if node.get("class") not in ("android.widget.Button", "android.widget.TextView"):
        continue
    label = node.get("text") or node.get("content-desc")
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

scroll_to_bottom() {
  local size width height
  size=$(adb shell wm size | tr -d '\r' | tail -1 | awk '{print $NF}')
  width=${size%x*}
  height=${size#*x}
  adb shell input swipe "$((width / 2))" "$((height * 3 / 4))" "$((width / 2))" "$((height / 3))" 320
}

screenshot() {
  if [[ -n "${WOKKER_SCREENSHOTS_DIR:-}" ]]; then
    mkdir -p "$WOKKER_SCREENSHOTS_DIR"
    adb exec-out screencap -p > "$WOKKER_SCREENSHOTS_DIR/$1.png"
  fi
}

sign_out() {
  tap_label 'Ещё'
  find_label 'Настройки приложения' >/dev/null
  scroll_to_bottom
  tap_label 'Выйти из аккаунта'
  find_label 'Вы вышли из аккаунта.' >/dev/null
}

sign_in() {
  local pid
  find_label 'edit:0' >/dev/null
  pid=$(adb shell pidof "$app" | tr -d '\r')
  debug_port=$(adb forward tcp:0 "localabstract:webview_devtools_remote_$pid")
  node "$(dirname "$0")/android-fill-login.mjs" "$debug_port" "$fixture"
  adb forward --remove "tcp:$debug_port"
  debug_port=''
  tap_label 'Войти'
  find_label 'Тестовый сотрудник' >/dev/null
  find_label 'Новости компании' >/dev/null
}

restart() {
  adb shell am force-stop "$app"
  adb shell am start -W -n "$app/.MainActivity"
}

find_label 'Вход в WOKKER ONE' >/dev/null
screenshot 01-login
sign_in
screenshot 02-home-light
adb shell run-as "$app" cat shared_prefs/wokker_mobile_session.xml | python3 -c   'import sys; s=sys.stdin.read(); assert "encrypted_refresh" in s and "wmr_" not in s and "wma_" not in s'

tap_label 'Персонал'
find_label 'Сотрудник А' >/dev/null
screenshot 03-people
tap_label 'Рестораны'
find_label 'Учебный ресторан' >/dev/null
screenshot 04-restaurants
adb shell input keyevent 4
find_label 'Сотрудник А' >/dev/null
tap_label 'Стандарты'
tap_label 'Открытие ресторана'
find_label 'Подготовьте зал и проверьте кассу перед открытием.' >/dev/null
screenshot 05-standards
tap_label 'Ещё'
tap_label 'Тёмная'
find_label 'Версия приложения 0.3.0' >/dev/null
screenshot 06-more-dark
tap_label 'Главная'
find_label 'Новости компании' >/dev/null
screenshot 07-home-dark
if [[ -n "${WOKKER_SCREENSHOTS_DIR:-}" ]]; then
  python3 - "$WOKKER_SCREENSHOTS_DIR/07-home-dark.png" <<'PYTHEME'
import sys

from PIL import Image

with Image.open(sys.argv[1]) as image:
    for y in (3, image.height - 4):
        assert max(image.getpixel((3, y))[:3]) < 100, 'Android system bars must use the dark background'
PYTHEME
fi

printf 'Valid HTTPS login and encrypted refresh verified. Testing offline restart.\n'
adb reverse --remove tcp:18443
restart
find_label 'Нет связи с сервером. Проверьте подключение и повторите попытку.' >/dev/null
adb reverse tcp:18443 tcp:18443
tap_label 'Повторить подключение'
find_label 'Тестовый сотрудник' >/dev/null
sign_out
if adb shell run-as "$app" grep -q encrypted_refresh shared_prefs/wokker_mobile_session.xml; then
  printf 'Refresh entry remains after logout.\n' >&2
  exit 1
fi

restart
find_label 'Вход в WOKKER ONE' >/dev/null
sign_in
sign_out
printf 'Verified native navigation, system Back, theme selection, TLS login, encrypted refresh, offline restart, restore, logout and re-login.\n'
