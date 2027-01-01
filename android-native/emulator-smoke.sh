#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source_dir="$PWD"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
test -n "$sdk"
tools="${ANDROID_BUILD_TOOLS:-$sdk/build-tools/35.0.0}"
adb="$sdk/platform-tools/adb"
export PATH="${JAVA_HOME:+$JAVA_HOME/bin:}$PATH"
w="$(mktemp -d)"
export ANDROID_AVD_HOME="$w/avd" ANDROID_USER_HOME="$w/android" ANDROID_SERIAL=emulator-5554
mkdir -p "$ANDROID_AVD_HOME" "$ANDROID_USER_HOME"
finish(){
  local status=$?
  # Shut down the isolated emulator before removing its writable AVD.
  if [[ -n "${emulator_pid:-}" ]]; then
    timeout 5 "$adb" emu kill >/dev/null 2>&1 || true
    kill "$emulator_pid" 2>/dev/null || true
    for attempt in 1 2 3 4 5; do
      kill -0 "$emulator_pid" 2>/dev/null || break
      sleep 1
    done
    kill -KILL "$emulator_pid" 2>/dev/null || true
    wait "$emulator_pid" 2>/dev/null || true
  fi
  if [[ -n "${fixture_pid:-}" ]]; then kill "$fixture_pid" 2>/dev/null || true; fi
  if [[ -n "${https_pid:-}" ]]; then kill "$https_pid" 2>/dev/null || true; fi
  if [[ -f "$w/emulator.log" ]]; then tail -35 "$w/emulator.log"; fi
  for attempt in 1 2 3; do
    if rm -rf -- "$w"; then return "$status"; fi
    sleep 1
  done
  echo "Temporary emulator directory requires runner cleanup." >&2
  return "$status"
}
trap finish EXIT
avd="$(find "$sdk/cmdline-tools" -type f -name avdmanager -print -quit)"
echo no | "$avd" create avd --name WokkerCI --package "system-images;android-35;default;x86_64" --force
"$adb" start-server
"$sdk/emulator/emulator" -avd WokkerCI -no-audio -no-window -no-snapshot -no-boot-anim -no-metrics -accel on -gpu swiftshader_indirect >"$w/emulator.log" 2>&1 &
emulator_pid=$!
"$sdk/emulator/emulator" -accel-check
if [[ "${NATIVE_CI_POSTGRES:-0}" == 1 ]]; then
  (cd "$source_dir/.." && PYTHONPATH=. python3 "$source_dir/tests/emulator_postgres.py") &
else
  python3 "$source_dir/tests/emulator_fixture.py" server &
fi
fixture_pid=$!
# Rebuild a disposable isolated copy with loopback transport. It is not a distributable artifact.
mkdir "$w/fixture-app"
client_dir="${NATIVE_CI_ROSTER_CLIENT:-$source_dir}"
notice_version="${NATIVE_CI_NOTIFICATION_VERSION:-}"
priority_mode="${NATIVE_CI_SALES_PRIORITY_ONLY:-}"
if [[ -n "$priority_mode" ]]; then
  test "${NATIVE_CI_POSTGRES:-0}" != 1
  test "${NATIVE_CI_DIRECT_UPDATE:-0}" != 1
  test -z "$notice_version"
  test -z "${NATIVE_CI_ROSTER_CLIENT:-}"
  case "$priority_mode" in
    baseline|reference) client_dir="${NATIVE_CI_SALES_BASELINE_SOURCE:?}" ;;
    candidate) test -z "${NATIVE_CI_SALES_BASELINE_SOURCE:-}" ;;
    *) exit 1 ;;
  esac
fi
if [[ -n "$notice_version" ]]; then
  test "${NATIVE_CI_POSTGRES:-0}" != 1
  test "${NATIVE_CI_DIRECT_UPDATE:-0}" != 1
  case "$notice_version" in
    16) client_dir="${NATIVE_CI_NOTIFICATION_V16_SOURCE:?}"; notice_name=1.0.5 ;;
    18) notice_name=1.0.7 ;;
    1900001000) notice_name=99.0.0-ci ;;
    *) exit 1 ;;
  esac
fi
cp -a "$client_dir"/{AndroidManifest.xml,build.sh,res,src} "$w/fixture-app/"
# Only the disposable mock fixture may inspect its encrypted app-private file.
if [[ "${NATIVE_CI_POSTGRES:-0}" != 1 ]]; then
  sed -i 's/android:allowBackup="false"/android:allowBackup="false" android:debuggable="true"/' "$w/fixture-app/AndroidManifest.xml"
fi
sed -i 's/android:usesCleartextTraffic="false"/android:usesCleartextTraffic="true"/' "$w/fixture-app/AndroidManifest.xml"
sed -i 's@new NativeHttp();@new NativeHttp(java.net.URI.create("http://127.0.0.1:39147"));@' "$w/fixture-app/src/ru/wokker/nativepilot/MainActivity.java"
# Optional screenshots: only the disposable loopback/mock build, never the real-backend CI build or deliverable APK.
if [[ -n "${NATIVE_CI_VISUAL_DIR:-}" ]]; then
  test "${NATIVE_CI_POSTGRES:-0}" != 1
  mkdir -p "$NATIVE_CI_VISUAL_DIR"
  sed -i 's/getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);//' "$w/fixture-app/src/ru/wokker/nativepilot/MainActivity.java"
fi
if [[ "${NATIVE_CI_DIRECT_UPDATE:-0}" == 1 ]]; then
  test "${NATIVE_CI_POSTGRES:-0}" != 1
  mkdir -p "$w/fixture-app/res/raw" "$w/fixture-app/res/xml"
  openssl req -new -x509 -nodes -newkey rsa:2048 -days 1 -subj /CN=localhost \
    -addext subjectAltName=DNS:localhost -addext basicConstraints=critical,CA:TRUE \
    -keyout "$w/tls-key.pem" -out "$w/fixture-app/res/raw/test_update_ca.pem"
  cat >"$w/fixture-app/res/xml/test_update_trust.xml" <<'XML'
<network-security-config>
  <base-config cleartextTrafficPermitted="true" />
  <domain-config cleartextTrafficPermitted="false">
    <domain>localhost</domain>
    <trust-anchors><certificates src="@raw/test_update_ca" /></trust-anchors>
  </domain-config>
</network-security-config>
XML
  sed -i 's/android:allowBackup="false"/android:allowBackup="false" android:networkSecurityConfig="@xml\/test_update_trust"/' "$w/fixture-app/AndroidManifest.xml"
  sed -i 's@^  \[\[ "\$origin" == .*@  [[ "$origin" == https://localhost:39148 ]] || {@' "$w/fixture-app/build.sh"
  sed -i 's@^            return "https://wokkeruser.ru".equals(s).*@            return "https://localhost:39148".equals(s) ? s : "";@' "$w/fixture-app/src/ru/wokker/nativepilot/DirectUpdate.java"
  export WOKKER_ANDROID_PILOT_UPDATE_ORIGIN=https://localhost:39148
fi
if [[ "${NATIVE_CI_DIRECT_UPDATE:-0}" == 1 || -n "$notice_version" ]]; then
  # Do not expose a synthetic receiver outside the disposable signed loopback fixture.
  mock_dir="$w/fixture-app/src/ru/wokker/nativepilot"
  cp "$source_dir/tests/SyntheticPush.java.fixture" "$mock_dir/SyntheticPush.java"
  cp "$source_dir/fcm-production/src/main/java/ru/wokker/nativepilot/"{ReleaseNotificationActivity,WorkNotificationActivity}.java "$mock_dir/"
  sed -i -e '/<application /i <uses-permission android:name="android.permission.POST_NOTIFICATIONS"/>' \
    -e '/<activity /i <receiver android:name=".SyntheticPush" android:exported="true" android:permission="android.permission.DUMP"/>' \
    -e '/<activity /i <activity android:name=".WorkNotificationActivity" android:exported="false" android:noHistory="true" android:theme="@android:style/Theme.NoDisplay"/>' \
    -e '/<activity /i <activity android:name=".ReleaseNotificationActivity" android:exported="false" android:noHistory="true" android:theme="@android:style/Theme.NoDisplay"/>' \
    "$w/fixture-app/AndroidManifest.xml"
fi
if [[ -n "$notice_version" ]]; then
  WOKKER_ANDROID_VERSION_CODE="$notice_version" WOKKER_ANDROID_VERSION_NAME="$notice_name" bash "$w/fixture-app/build.sh"
elif [[ -n "${NATIVE_CI_ROSTER_CLIENT:-}" ]]; then
  test "${NATIVE_CI_POSTGRES:-0}" == 1
  WOKKER_ANDROID_VERSION_CODE=16 WOKKER_ANDROID_VERSION_NAME=1.0.5 bash "$w/fixture-app/build.sh"
else
  bash "$w/fixture-app/build.sh"
fi
keytool -genkeypair -keystore "$w/test-only.jks" -alias local-test -storepass testonly -keypass testonly -dname "CN=Isolated CI" -keyalg RSA -validity 1
"$tools/apksigner" sign --ks "$w/test-only.jks" --ks-pass pass:testonly --out "$w/signed-fixture.apk" "$w/fixture-app/build/Wokker-Native-Internal-UNSIGNED.apk"
if [[ "${NATIVE_CI_DIRECT_UPDATE:-0}" == 1 ]]; then
  WOKKER_ANDROID_VERSION_CODE=2 WOKKER_ANDROID_VERSION_NAME=0.1.1-update-ci bash "$w/fixture-app/build.sh"
  "$tools/apksigner" sign --ks "$w/test-only.jks" --ks-pass pass:testonly --out "$w/signed-upgrade.apk" "$w/fixture-app/build/Wokker-Native-Internal-UNSIGNED.apk"
  bash "$source_dir/verify-update.sh" "$w/signed-fixture.apk" "$w/signed-upgrade.apk"
  export WOKKER_TEST_UPDATE_MODE="$w/update-mode"
  printf '%s' stale > "$WOKKER_TEST_UPDATE_MODE"
  python3 "$source_dir/tests/update_https_fixture.py" "$w/signed-upgrade.apk" \
    "$w/fixture-app/res/raw/test_update_ca.pem" "$w/tls-key.pem" "$WOKKER_TEST_UPDATE_MODE" &
  https_pid=$!
fi
booted=
for ((i=0;i<80;i++)); do
  kill -0 "$emulator_pid"
  if [[ "$(timeout 5 "$adb" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)" = 1 ]]; then booted=yes; break; fi
  sleep 3
done
test -n "$booted"
kill -0 "$fixture_pid"
if [[ "${NATIVE_CI_POSTGRES:-0}" == 1 ]]; then
  test "$(curl -sS -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:39147/api/wokker/native/v1/workspace)" = 401
fi
"$adb" reverse tcp:39147 tcp:39147
"$adb" shell wm size 320x720
"$adb" shell wm density 160
"$adb" shell settings put system font_scale 1.5
"$adb" shell settings put secure show_ime_with_hard_keyboard 1
"$adb" shell wm size
"$adb" shell wm density
"$adb" shell settings get system font_scale
"$adb" shell input keyevent 82
"$adb" install -r "$w/signed-fixture.apk"
if [[ -n "$priority_mode" ]]; then
  "$adb" shell wm size 390x844
  "$adb" shell settings put system font_scale 1.0
  python3 "$source_dir/tests/emulator_fixture.py" "sales-priority-$priority_mode" "$adb"
  exit 0
fi
if [[ -n "$notice_version" ]]; then
  installed="$("$adb" shell dumpsys package ru.wokker.nativepilot)"
  grep -Fq "versionName=$notice_name" <<< "$installed"
  "$adb" shell wm size 390x844
  "$adb" shell settings put system font_scale 1.0
  "$adb" shell pm grant ru.wokker.nativepilot android.permission.POST_NOTIFICATIONS
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  python3 "$source_dir/tests/emulator_fixture.py" "work-$notice_version" "$adb"
  exit 0
fi
if [[ -n "${NATIVE_CI_ROSTER_CLIENT:-}" ]]; then
  installed="$("$adb" shell dumpsys package ru.wokker.nativepilot)"
  grep -Fq 'versionCode=16 ' <<< "$installed"
  grep -Fq 'versionName=1.0.5' <<< "$installed"
  "$adb" shell wm size 360x800
  "$adb" shell settings put system font_scale 1.0
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  python3 "$source_dir/tests/emulator_fixture.py" roster-v16 "$adb"
  exit 0
fi
if [[ "${NATIVE_CI_ROSTER_V7:-0}" == 1 ]]; then
  test "${NATIVE_CI_POSTGRES:-0}" == 1
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  python3 "$source_dir/tests/emulator_fixture.py" schedule-v7-real "$adb"
  python3 -c 'import os, psycopg2; conn=psycopg2.connect(os.environ["DATABASE_URL"]); cur=conn.cursor(); cur.execute("SELECT COUNT(*) FROM web_sessions"); assert cur.fetchone()==(0,), "Native logout did not remove the sessions"'
  exit 0
fi
if [[ "${NATIVE_CI_SCHEDULE_V7_ONLY:-0}" == 1 ]]; then
  test "${NATIVE_CI_POSTGRES:-0}" != 1
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  python3 "$source_dir/tests/emulator_fixture.py" schedule-v7-320 "$adb"
  "$adb" shell wm size 390x844
  "$adb" shell settings put system font_scale 1.0
  "$adb" shell pm clear ru.wokker.nativepilot
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  python3 "$source_dir/tests/emulator_fixture.py" schedule-v7-390 "$adb"
  kill "$fixture_pid"; wait "$fixture_pid" || true
  python3 "$source_dir/tests/personal_week_emulator.py" server &
  fixture_pid=$!
  for ((i=0;i<20;i++)); do
    if curl -fsS -m 2 http://127.0.0.1:39147/__personal_state; then break; fi
    sleep 1
  done
  kill -0 "$fixture_pid"
  python3 "$source_dir/tests/personal_week_emulator.py" ui "$adb"
  exit 0
fi
if [[ "${NATIVE_CI_DIRECT_UPDATE:-0}" == 1 ]]; then
  "$adb" reverse tcp:39148 tcp:39148
  "$adb" shell wm size 390x844
  "$adb" shell settings put system font_scale 1.0
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  if [[ -n "${NATIVE_CI_VISUAL_DIR:-}" ]]; then
    "$adb" shell wm size 360x800
    python3 "$source_dir/tests/emulator_fixture.py" tu-design "$adb"
    "$adb" shell wm size 390x844
    "$adb" shell pm clear ru.wokker.nativepilot
    "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  fi
  "$adb" shell pm grant ru.wokker.nativepilot android.permission.POST_NOTIFICATIONS
  python3 "$source_dir/tests/emulator_fixture.py" direct-update "$adb"
  exit 0
fi
if [[ "${NATIVE_CI_POSTGRES:-0}" == 1 ]]; then
  first_install="$("$adb" shell dumpsys package ru.wokker.nativepilot | awk '/firstInstallTime=/{print; exit}')"
  test -n "$first_install"
  WOKKER_ANDROID_VERSION_CODE=2 WOKKER_ANDROID_VERSION_NAME=0.1.1-ci bash "$w/fixture-app/build.sh"
  "$tools/apksigner" sign --ks "$w/test-only.jks" --ks-pass pass:testonly --out "$w/signed-upgrade.apk" "$w/fixture-app/build/Wokker-Native-Internal-UNSIGNED.apk"
  bash "$source_dir/verify-update.sh" "$w/signed-fixture.apk" "$w/signed-upgrade.apk"
  "$adb" install -r "$w/signed-upgrade.apk"
  installed="$("$adb" shell dumpsys package ru.wokker.nativepilot)"
  grep -Fq 'versionCode=2 ' <<< "$installed"
  grep -Fq "$first_install" <<< "$installed"
fi
"$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
if [[ "${NATIVE_CI_POSTGRES:-0}" != 1 ]]; then
  python3 "$source_dir/tests/emulator_fixture.py" vitrine "$adb"
  python3 "$source_dir/tests/emulator_fixture.py" entry320 "$adb"
  "$adb" shell pm clear ru.wokker.nativepilot
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
fi
python3 "$source_dir/tests/emulator_fixture.py" ui "$adb"

if [[ "${NATIVE_CI_POSTGRES:-0}" == 1 ]]; then
  python3 -c 'import os, psycopg2; conn=psycopg2.connect(os.environ["DATABASE_URL"]); cur=conn.cursor(); cur.execute("SELECT COUNT(*) FROM web_sessions"); assert cur.fetchone()==(0,), "Native logout did not remove the sessions"'
else
  "$adb" shell am force-stop ru.wokker.nativepilot
  "$adb" shell wm size 390x844
  "$adb" shell settings put system font_scale 1.0
  "$adb" shell pm clear ru.wokker.nativepilot
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  python3 "$source_dir/tests/emulator_fixture.py" entry390 "$adb"
  "$adb" shell pm clear ru.wokker.nativepilot
  "$adb" shell am start -n ru.wokker.nativepilot/.MainActivity
  python3 "$source_dir/tests/emulator_fixture.py" dock "$adb"
fi
