#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${ANDROID_PLATFORM_JAR:?Set ANDROID_PLATFORM_JAR to an Android 35 platform jar}"
: "${ANDROID_BUILD_TOOLS:?Set ANDROID_BUILD_TOOLS to the Android 35 build tools directory}"
: "${WOKKER_KEYSTORE:?Signing keystore required}"
: "${WOKKER_KEY_ALIAS:?Signing key alias required}"
: "${WOKKER_SIGN_STOREPASS:?Signing keystore password required}"
export WOKKER_SIGN_STOREPASS
TOOLS="$ANDROID_BUILD_TOOLS"
rm -rf build
mkdir -p build/classes build/dex
"$TOOLS/aapt2" compile --dir res -o build/resources.zip
"$TOOLS/aapt2" link -I "$ANDROID_PLATFORM_JAR" --manifest AndroidManifest.xml -o build/base.apk build/resources.zip
javac --release 8 -encoding UTF-8 -classpath "$ANDROID_PLATFORM_JAR" -d build/classes $(find src -name '*.java' -print)
jar cf build/classes.jar -C build/classes .
"$TOOLS/d8" --release --min-api 26 --lib "$ANDROID_PLATFORM_JAR" --output build/dex build/classes.jar
zip -qj build/base.apk build/dex/classes.dex
"$TOOLS/zipalign" -f -p 4 build/base.apk build/aligned.apk
"$TOOLS/apksigner" sign --ks "$WOKKER_KEYSTORE" --ks-key-alias "$WOKKER_KEY_ALIAS" --ks-pass env:WOKKER_SIGN_STOREPASS --out build/WOKKER-Sales-0.1.14-pilot.apk build/aligned.apk
"$TOOLS/apksigner" verify --verbose --print-certs build/WOKKER-Sales-0.1.14-pilot.apk
"$TOOLS/aapt2" dump badging build/WOKKER-Sales-0.1.14-pilot.apk | head -15
