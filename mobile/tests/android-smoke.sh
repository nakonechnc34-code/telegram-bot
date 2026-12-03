#!/usr/bin/env bash
set -euo pipefail

apk="${1:?Pass the APK path}"
fixture="${2:?Pass the isolated server fixture path}"
stand_certificate="${3:?Pass the public test certificate}"
app=ru.wokker.one.pilot
private_files="/data/user/0/$app/files"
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

open_control() {
  ui tap '.tabs a[href="#more"]' 'Ещё'
  ui tap '#workspace a[href="#control"]' 'CONTROL'
  ui wait '#workspace h2' 'Назначенные проверки · 1'
}

change_server_revision() {
  python3 - "$fixture" "$stand_certificate" <<'PYREVISION'
import json
import ssl
import sys
from urllib.request import Request, urlopen

with open(sys.argv[1]) as file:
    fixture = json.load(file)
tls = ssl.create_default_context(cafile=sys.argv[2])
headers = {'Authorization': 'Bearer ' + fixture['control'], 'Content-Type': 'application/json'}

def post(path, body):
    request = Request(fixture['origin'] + '/api/control/' + path,
                      data=json.dumps(body).encode(), headers=headers)
    with urlopen(request, context=tls, timeout=5) as response:
        return json.load(response)

drafts = [row for row in post('checks', {})['checks'] if row['restaurant_key'] == fixture['restaurant']
          and row['completed_at'] is None and row['definition']['title'].startswith('Пилотный аудит CONTROL ')]
assert len(drafts) == 1
check = drafts[0]['id']
state = post('checks/draft', {'id': check})
state['draft']['answers']['0:0']['comment'] = 'Версия другого клиента'
state['draft']['comments']['0:0'] = 'Версия другого клиента'
saved = post('checks/draft/save', {'id': check, 'revision': state['revision'], 'draft': state['draft']})
assert saved['revision'] == state['revision'] + 1
PYREVISION
}

audit_cycle() {
  local restaurant template
  read -r restaurant template < <(python3 -c 'import json,sys; p=json.load(open(sys.argv[1])); print(p["restaurant"],p["audit_template"])' "$fixture")
  open_control
  screenshot 08-control
  ui tap '#workspace a[href="#control/start"]' 'Начать аудит'
  ui wait '#workspace h2' 'Новый аудит'
  ui value '#workspace label:nth-of-type(1) select' "$restaurant"
  ui value '#workspace label:nth-of-type(2) select' "$template"
  ui tap '#workspace button' 'Начать проверку'
  ui wait '#workspace h2' 'Чистые столы'
  ui value '#workspace section.card select:has(option[value=no])' no
  ui value '#workspace textarea' 'Синтетический комментарий'
  ui wait '#workspace .control-notice' 'Черновик сохранён'
  adb reverse --remove tcp:18443
  ui value '#workspace textarea' 'Изменение без сети'
  ui wait '#workspace .control-notice' 'Связь прервалась. Изменения остались на этом экране. Повторите после подключения.'
  adb reverse tcp:18443 tcp:18443
  ui tap '#workspace button' 'Сохранить сейчас'
  ui wait '#workspace .control-notice' 'Черновик сохранён'
  restart
  ui wait '#workspace h1' 'Тестовый сотрудник'
  open_control
  ui tap '#workspace a' 'Продолжить проверку'
  ui checkValue '#workspace textarea' 'Изменение без сети'
  change_server_revision
  ui value '#workspace textarea' 'Изменение без сети и после конфликта'
  ui wait '#workspace .control-notice' 'Ревизия черновика изменилась. Выберите, какую версию оставить.'
  ui tap '#workspace button' 'Сохранить мои изменения'
  ui tap '#workspace dialog[open] button' 'Сохранить мою версию'
  ui wait '#workspace .control-notice' 'Черновик сохранён'
  adb reverse --remove tcp:18443
  ui file '#workspace .control-photo-picker input[type=file]' "$private_files/audit-photo.png"
  ui wait '#workspace .control-notice' 'Связь прервалась. Изменения остались на этом экране. Повторите после подключения.'
  adb reverse tcp:18443 tcp:18443
  ui tap '#workspace button' 'Повторить отправку вложения'
  ui wait '#workspace .control-notice' 'Фото сохранено'
  ui file '#workspace .control-photos input[type=file]' "$private_files/audit-photo.png"
  ui wait '#workspace .control-notice' 'Фото сохранено'
  ui wait '#workspace h2' 'Чистые столы'
  screenshot 09-audit
  adb reverse --remove tcp:18443
  ui file '#control-receipt-file' "$private_files/audit-receipt.png"
  ui wait '#workspace .control-notice' 'Связь прервалась. Изменения остались на этом экране. Повторите после подключения.'
  adb reverse tcp:18443 tcp:18443
  ui tap '#workspace button' 'Повторить отправку вложения'
  ui wait '#workspace .control-notice' 'Чек сохранён на сервере'
  screenshot 10-receipt
  ui tap '#workspace button' 'Завершить проверку'
  ui tap '#workspace dialog[open] button' 'Подтвердить завершение'
  ui wait '#workspace h2' 'Итоговый отчёт'
  ui wait '#workspace .control-score' '0%'
  ui tap '#workspace button' 'Получить PDF'
  ui wait '#workspace button' 'Открыть загруженный PDF'
  adb exec-out run-as "$app" cat cache/control-reports/WOKKER-Control.pdf | python3 -c \
    'import sys; body=sys.stdin.buffer.read(); assert body.startswith(b"%PDF-") and len(body)>100'
  screenshot 11-report
  ui tap '.tabs a[href="#home"]' 'Главная'
  ui wait '#workspace h2' 'Новости компании'
}

adb reverse tcp:18443 tcp:18443
adb install -r "$apk"
adb shell run-as "$app" mkdir -p no_backup files
adb shell "run-as $app sh -c 'cat > no_backup/wokker-stand.pem'" < "$stand_certificate"
adb shell "run-as $app sh -c 'cat > files/audit-photo.png'" < "$(dirname "$fixture")/audit-photo.png"
adb shell "run-as $app sh -c 'cat > files/audit-receipt.png'" < "$(dirname "$fixture")/audit-receipt.png"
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
ui wait 'html[data-theme=dark] #workspace .version' 'Версия приложения 0.4.0'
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
audit_cycle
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
