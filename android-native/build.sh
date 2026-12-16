#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
test -n "$sdk" || { echo "Set ANDROID_SDK_ROOT" >&2; exit 1; }
platform="${ANDROID_PLATFORM_JAR:-$sdk/platforms/android-35/android.jar}"
tools="${ANDROID_BUILD_TOOLS:-$sdk/build-tools/35.0.0}"
export PATH="${JAVA_HOME:+$JAVA_HOME/bin:}$PATH"
variant="${WOKKER_ANDROID_VARIANT:-production}"
case "$variant" in
  production) output=build; resources=res; apk=Wokker-Native-Internal-UNSIGNED.apk ;;
  preview)
    [[ -z "${WOKKER_ANDROID_PILOT_UPDATE_ORIGIN:-}" ]] || {
      echo 'Wokker Test cannot include the work updater.' >&2; exit 1;
    }
    output=build/preview; resources="$output/resources"; apk=Wokker-Test-UNSIGNED.apk ;;
  *) echo 'Unknown WOKKER_ANDROID_VARIANT (expected production or preview).' >&2; exit 1 ;;
esac
mkdir -p "$output"
# Fresh intermediates: never reuse variant classes, manifests or resources.
rm -rf -- "$output/classes" "$output/dex" "$output/ru"
mkdir -p "$output/classes" "$output/dex"
if [[ "$variant" == preview ]]; then
  rm -rf -- "$resources"
  mkdir -p "$resources"
  cp -R res/. "$resources/"
  mkdir -p "$resources/raw"
  python3 preview/make_data.py "$resources/raw/wokker_preview.json"
  cp preview/wokker_test.xml "$resources/drawable/wokker_test.xml"
fi
"$tools/aapt2" compile --dir "$resources" -o "$output/res.zip"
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
manifest_package=()
if [[ "$variant" == preview ]]; then
  manifest="$output/AndroidManifest-preview.xml"
  sed -e '/android.permission.INTERNET/d' \
      -e 's/android:label="Wokker"/android:label="Wokker Тест"/' \
      -e 's#android:icon="@drawable/wokker"#android:icon="@drawable/wokker_test"#' \
      -e 's/android:name=".MainActivity"/android:name="ru.wokker.nativepilot.MainActivity"/' \
      AndroidManifest.xml > "$manifest"
  manifest_package=(--rename-manifest-package ru.wokker.nativepilot.test --custom-package ru.wokker.nativepilot)
  if [[ "${#version[@]}" == 0 ]]; then
    version=(--replace-version --version-code 1 --version-name 0.1.0-test)
  fi
fi
if [[ -n "${WOKKER_ANDROID_PILOT_UPDATE_ORIGIN:-}" ]]; then
  origin="$WOKKER_ANDROID_PILOT_UPDATE_ORIGIN"
  [[ "$origin" == "https://wokkeruser.ru" ]] || {
    echo 'Protected updater requires the verified corporate Wokker origin.' >&2; exit 1;
  }
  manifest="$output/AndroidManifest-pilot-update.xml"
  sed -e '/<application /i <uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES"/>' \
      -e '/<application /i <queries><intent><action android:name="android.intent.action.INSTALL_PACKAGE"/><data android:scheme="content"/></intent></queries>' \
      -e "/<activity /i <meta-data android:name=\"wokker.updates.origin\" android:value=\"$origin\"/>" \
      -e '/<activity /i <provider android:name=".UpdateProvider" android:authorities="ru.wokker.nativepilot.update" android:exported="false" android:grantUriPermissions="true"/>' \
      AndroidManifest.xml > "$manifest"
fi
"$tools/aapt2" link "${version[@]}" "${manifest_package[@]}" -I "$platform" --manifest "$manifest" --java "$output" -o "$output/base.apk" "$output/res.zip"
java_roots=(src "$output/ru")
java_exclude=()
if [[ "$variant" == preview ]]; then
  java_roots+=(variants/preview)
  java_exclude=(! -path src/ru/wokker/nativepilot/BuildChannel.java)
fi
sources=()
while IFS= read -r source; do sources+=("$source"); done < <(find "${java_roots[@]}" -name '*.java' "${java_exclude[@]}")
javac --release 8 -encoding UTF-8 -classpath "$platform" -d "$output/classes" "${sources[@]}"
jar cf "$output/classes.jar" -C "$output/classes" .
"$tools/d8" --min-api 26 --lib "$platform" --output "$output/dex" "$output/classes.jar"
(cd "$output/dex"; zip -q ../base.apk classes.dex)
"$tools/zipalign" -f -p 4 "$output/base.apk" "$output/$apk"
"$tools/aapt" dump permissions "$output/$apk"
"$tools/aapt" dump badging "$output/$apk"
