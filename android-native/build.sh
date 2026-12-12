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
"$tools/aapt2" link -I "$platform" --manifest AndroidManifest.xml --java build -o build/base.apk build/res.zip
javac --release 8 -encoding UTF-8 -classpath "$platform" -d build/classes $(find src build/ru -name '*.java')
jar cf build/classes.jar -C build/classes .
"$tools/d8" --min-api 26 --lib "$platform" --output build/dex build/classes.jar
(cd build/dex; zip -q ../base.apk classes.dex)
"$tools/zipalign" -f -p 4 build/base.apk build/Wokker-Native-Internal-UNSIGNED.apk
"$tools/aapt" dump permissions build/Wokker-Native-Internal-UNSIGNED.apk
"$tools/aapt" dump badging build/Wokker-Native-Internal-UNSIGNED.apk
