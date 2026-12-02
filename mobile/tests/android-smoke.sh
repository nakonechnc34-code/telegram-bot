#!/usr/bin/env bash
set -euo pipefail

apk="${1:?Pass the APK path}"
app=ru.wokker.one.pilot
dump=$(mktemp)
trap 'rm -f -- "$dump"' EXIT

adb install -r "$apk"
adb shell svc wifi disable
adb shell svc data disable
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
for node in tree.iter("node"):
    if sys.argv[2] not in (node.get("text"), node.get("content-desc")):
        continue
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
  return 1
}

find_label 'Вход в WOKKER ONE' >/dev/null
read -r x y < <(find_label 'Работа')
adb shell input tap "$x" "$y"
find_label 'Рабочее пространство' >/dev/null
find_label 'CONTROL' >/dev/null
adb shell input keyevent 4
find_label 'Вход в WOKKER ONE' >/dev/null
printf 'Installed and verified launch, navigation and back with network off.\n'
