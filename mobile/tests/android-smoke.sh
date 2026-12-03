#!/usr/bin/env bash
set -euo pipefail

apk="${1:?Pass the APK path}"
fixture="${2:?Pass the isolated server fixture path}"
stand_certificate="${3:?Pass the public test certificate}"
app=ru.wokker.one.pilot
webview="$(dirname "$0")/android-webview.mjs"
debug_port=''

remove_forward() {
  if [[ -n "$debug_port" ]]; then
    adb forward --remove "tcp:$debug_port" >/dev/null 2>&1 || true
    debug_port=''
  fi
}

cleanup() {
  remove_forward
  adb reverse --remove tcp:18443 >/dev/null 2>&1 || true
}
trap cleanup EXIT

start() {
  local pid
  adb shell am start -W -n "$app/.MainActivity"
  pid=$(adb shell pidof "$app" | tr -d '\r')
  debug_port=$(adb forward tcp:0 "localabstract:webview_devtools_remote_$pid")
}

restart() {
  remove_forward
  adb shell am force-stop "$app"
  start
}

ui() {
  local action="$1"
  shift
  if ! node "$webview" "$debug_port" "$action" "$@"; then
    if [[ "$action" != fill ]]; then screenshot failure; fi
    return 1
  fi
}

screenshot() {
  if [[ -n "${WOKKER_SCREENSHOTS_DIR:-}" ]]; then
    mkdir -p "$WOKKER_SCREENSHOTS_DIR"
    adb exec-out screencap -p > "$WOKKER_SCREENSHOTS_DIR/$1.png"
  fi
}

sign_in() {
  ui wait '#login-title' 'Вход в WOKKER ONE'
  ui fill "$fixture"
  ui tap '#login-form button[type=submit]' 'Войти'
  ui wait '#workspace h1' 'Тестовый сотрудник'
  ui wait '#workspace h2' 'Новости компании'
}

sign_out() {
  ui tap '.tabs a[href="#more"]' 'Ещё'
  ui tap '#workspace .logout' 'Выйти из аккаунта'
  ui wait '#login-note' 'Вы вышли из аккаунта.'
}

adb reverse tcp:18443 tcp:18443
adb install -r "$apk"
adb shell run-as "$app" mkdir -p no_backup
adb shell "run-as $app sh -c 'cat > no_backup/wokker-stand.pem'" < "$stand_certificate"
adb shell input keyevent 82
start
ui wait '#login-title' 'Вход в WOKKER ONE'
screenshot 01-login
sign_in
screenshot 02-home-light
adb shell run-as "$app" cat shared_prefs/wokker_mobile_session.xml | python3 -c \
  'import sys; s=sys.stdin.read(); assert "encrypted_refresh" in s and "wmr_" not in s and "wma_" not in s'

ui tap '.tabs a[href="#people"]' 'Персонал'
ui wait '#workspace li strong' 'Сотрудник А'
screenshot 03-people
ui tap '.tabs a[href="#restaurants"]' 'Рестораны'
ui wait '#workspace li strong' 'Учебный ресторан'
screenshot 04-restaurants
adb shell input keyevent 4
ui wait '#workspace li strong' 'Сотрудник А'
ui tap '.tabs a[href="#standards"]' 'Стандарты'
ui tap '#workspace .publication-toggle' 'Открытие ресторана'
ui wait '#workspace .publication-text' 'Подготовьте зал и проверьте кассу перед открытием.'
screenshot 05-standards
ui tap '.tabs a[href="#more"]' 'Ещё'
ui tap '#workspace input[value=dark]'
ui wait 'html[data-theme=dark] #workspace .version' 'Версия приложения 0.3.0'
screenshot 06-more-dark
ui tap '.tabs a[href="#home"]' 'Главная'
ui wait '#workspace h2' 'Новости компании'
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

printf 'Verified real TLS login, Android Back, native navigation, dark system bars and encrypted refresh.\n'
adb reverse --remove tcp:18443
restart
ui wait '#login-note' 'Нет связи с сервером. Проверьте подключение и повторите попытку.'
adb reverse tcp:18443 tcp:18443
ui tap '#retry' 'Повторить подключение'
ui wait '#workspace h1' 'Тестовый сотрудник'
sign_out
if adb shell run-as "$app" grep -q encrypted_refresh shared_prefs/wokker_mobile_session.xml; then
  printf 'Refresh entry remains after logout.\n' >&2
  exit 1
fi

restart
sign_in
sign_out
printf 'Verified offline restart, session restore, logout and re-login in the installed APK.\n'
