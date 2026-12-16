#!/usr/bin/env bash
# Inspect manifest and package identifiers; never sign, install or publish.
set -euo pipefail
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
tools="${ANDROID_BUILD_TOOLS:-$sdk/build-tools/35.0.0}"
preview="${1:?pass preview APK}"
preview_badging="$("$tools/aapt" dump badging "$preview")"
grep -Fq "package: name='ru.wokker.nativepilot.test'" <<< "$preview_badging"
grep -Fq "application-label:'Wokker Тест'" <<< "$preview_badging"
grep -Fq "launchable-activity: name='ru.wokker.nativepilot.MainActivity'" <<< "$preview_badging"
manifest="$("$tools/aapt" dump xmltree "$preview" AndroidManifest.xml)"
if grep -Eq 'uses-permission|E: provider|E: receiver|E: service|wokker.updates.origin|sharedUserId|debuggable|networkSecurityConfig' <<< "$manifest"; then
  echo 'Unexpected preview capability or component in manifest.' >&2; exit 1
fi
grep -Eq 'android:allowBackup.*0x0$' <<< "$manifest"
grep -Eq 'android:usesCleartextTraffic.*0x0$' <<< "$manifest"
if [[ $# == 2 ]]; then
  prod_badging="$("$tools/aapt" dump badging "$2")"
  grep -Fq "package: name='ru.wokker.nativepilot'" <<< "$prod_badging"
  prod_manifest="$("$tools/aapt" dump xmltree "$2" AndroidManifest.xml)"
  grep -Fq "ru.wokker.nativepilot.update" <<< "$prod_manifest"
  grep -Fq "android.permission.REQUEST_INSTALL_PACKAGES" <<< "$prod_manifest"
fi
echo 'PASS: isolated preview package, no work permissions/providers; work identity preserved'
