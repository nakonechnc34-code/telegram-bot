#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
test -n "$sdk" || { echo "Set ANDROID_SDK_ROOT" >&2; exit 1; }
platform="${ANDROID_PLATFORM_JAR:-$sdk/platforms/android-35/android.jar}"
tools="${ANDROID_BUILD_TOOLS:-$sdk/build-tools/35.0.0}"
export PATH="${JAVA_HOME:+$JAVA_HOME/bin:}$PATH"
mkdir -p build/classes build/dex
"$tools/aapt2" compile --dir res -o build/res.zip
version=()
if [[ -n "${WOKKER_ANDROID_VERSION_CODE:-}" || -n "${WOKKER_ANDROID_VERSION_NAME:-}" ]]; then
  [[ "${WOKKER_ANDROID_VERSION_CODE:-}" =~ ^[1-9][0-9]{0,9}$ ]] &&
    (( WOKKER_ANDROID_VERSION_CODE <= 2100000000 )) &&
    [[ "${WOKKER_ANDROID_VERSION_NAME:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-+][A-Za-z0-9.-]+)?$ ]] || {
    echo 'Укажите корректные WOKKER_ANDROID_VERSION_CODE и WOKKER_ANDROID_VERSION_NAME вместе.' >&2
    exit 1
  }
  version=(--replace-version --version-code "$WOKKER_ANDROID_VERSION_CODE" --version-name "$WOKKER_ANDROID_VERSION_NAME")
fi
manifest=AndroidManifest.xml
if [[ -n "${WOKKER_ANDROID_PILOT_UPDATE_ORIGIN:-}" ]]; then
  origin="$WOKKER_ANDROID_PILOT_UPDATE_ORIGIN"
  [[ "$origin" =~ ^https://[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}$ ]] || {
    echo 'Pilot updater requires a fixed HTTPS origin without port, path or credentials.' >&2; exit 1;
  }
  manifest=build/AndroidManifest-pilot-update.xml
  sed -e '/<application /i <uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES"/>' \
      -e '/<application /i <queries><intent><action android:name="android.intent.action.INSTALL_PACKAGE"/><data android:scheme="content"/></intent></queries>' \
      -e "/<activity /i <meta-data android:name=\"wokker.updates.origin\" android:value=\"$origin\"/>" \
      -e '/<activity /i <provider android:name=".UpdateProvider" android:authorities="ru.wokker.nativepilot.update" android:exported="false" android:grantUriPermissions="true"/>' \
      AndroidManifest.xml > "$manifest"
fi
"$tools/aapt2" link "${version[@]}" -I "$platform" --manifest "$manifest" --java build -o build/base.apk build/res.zip
javac --release 8 -encoding UTF-8 -classpath "$platform" -d build/classes $(find src build/ru -name '*.java')
jar cf build/classes.jar -C build/classes .
"$tools/d8" --min-api 26 --lib "$platform" --output build/dex build/classes.jar
(cd build/dex; zip -q ../base.apk classes.dex)
"$tools/zipalign" -f -p 4 build/base.apk build/Wokker-Native-Internal-UNSIGNED.apk
"$tools/aapt" dump permissions build/Wokker-Native-Internal-UNSIGNED.apk
"$tools/aapt" dump badging build/Wokker-Native-Internal-UNSIGNED.apk
