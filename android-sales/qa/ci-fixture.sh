#!/usr/bin/env bash
set -euo pipefail
app="$(cd "$(dirname "$0")/.." && pwd)"
qa="$app/qa"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
cp -r "$app/src" "$app/res" "$app/AndroidManifest.xml" "$app/build.sh" "$work/"
cp "$qa/fixture/SalesApi.java" "$work/src/ru/wokker/sales/SalesApi.java"
cp "$qa/fixture/TypographyProbe.java" "$work/src/ru/wokker/sales/TypographyProbe.java"
sed -i "/super.onCreate(b);/a\        TypographyProbe.attach(this);" "$work/src/ru/wokker/sales/MainActivity.java"
# Only for screenshots of synthetic UI. The staff APK retains FLAG_SECURE.
sed -i '/FLAG_SECURE/d' "$work/src/ru/wokker/sales/MainActivity.java"
sed -i 's/package="ru.wokker.sales.pilot"/package="ru.wokker.sales.qa"/; /android.permission.INTERNET/d' "$work/AndroidManifest.xml"
export WOKKER_KEYSTORE="$work/qa.p12" WOKKER_KEY_ALIAS=sales-qa
export WOKKER_SIGN_STOREPASS="$(openssl rand -hex 24)"
keytool -genkeypair -storetype PKCS12 -keystore "$WOKKER_KEYSTORE" -storepass:env WOKKER_SIGN_STOREPASS -alias "$WOKKER_KEY_ALIAS" -keyalg RSA -keysize 2048 -validity 2 -dname 'CN=Native Sales QA'
bash "$work/build.sh"
export WOKKER_ADB="$(command -v adb)"
adb install -r "$work/build/WOKKER-Sales-0.1.0-pilot.apk"
python3 "$qa/robot.py" normal
python3 "$qa/robot.py" large
