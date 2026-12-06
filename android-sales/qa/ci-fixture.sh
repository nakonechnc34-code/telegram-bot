#!/usr/bin/env bash
set -euo pipefail
app="$(cd "$(dirname "$0")/.." && pwd)"
qa="$app/qa"
work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT
cp -r "$app/src" "$app/res" "$app/AndroidManifest.xml" "$app/build.sh" "$work/"
cp "$qa/fixture/SalesApi.java" "$work/src/ru/wokker/sales/SalesApi.java"
cp "$qa/fixture/TypographyProbe.java" "$work/src/ru/wokker/sales/TypographyProbe.java"
sed -i "/super.onCreate(b);/a\        TypographyProbe.attach(this); SalesApi.fixtureContext(this);" "$work/src/ru/wokker/sales/MainActivity.java"
# Only for screenshots of synthetic UI. The staff APK retains FLAG_SECURE.
sed -i '/FLAG_SECURE/d' "$work/src/ru/wokker/sales/MainActivity.java"
sed -i 's/package="ru.wokker.sales.pilot"/package="ru.wokker.sales.qa"/; /android.permission.INTERNET/d; s/<application /<application android:debuggable="true" /' "$work/AndroidManifest.xml"
grep -q 'SalesApi.fixtureContext(this)' "$work/src/ru/wokker/sales/MainActivity.java"
if grep -q 'android.permission.INTERNET' "$work/AndroidManifest.xml"; then exit 1; fi
grep -q 'package="ru.wokker.sales.qa"' "$work/AndroidManifest.xml"
export WOKKER_KEYSTORE="$work/qa.p12" WOKKER_KEY_ALIAS=sales-qa
export WOKKER_SIGN_STOREPASS="$(openssl rand -hex 24)"
keytool -genkeypair -storetype PKCS12 -keystore "$WOKKER_KEYSTORE" -storepass:env WOKKER_SIGN_STOREPASS -alias "$WOKKER_KEY_ALIAS" -keyalg RSA -keysize 2048 -validity 2 -dname 'CN=Native Sales QA'
bash "$work/build.sh"
export WOKKER_ADB="$(command -v adb)"
shopt -s nullglob
artifacts=("$work"/build/WOKKER-Sales-*.apk)
[[ ${#artifacts[@]} -eq 1 ]]
adb install -r "${artifacts[0]}"
case "${WOKKER_QA_MODE:-all}" in
  preview)
    WOKKER_QA_PREVIEW=1 python3 "$qa/robot.py" normal
    WOKKER_QA_PREVIEW=1 python3 "$qa/robot.py" large
    ;;
  normal|large) python3 "$qa/robot.py" "$WOKKER_QA_MODE" ;;
  all)
    python3 "$qa/robot.py" normal
    python3 "$qa/robot.py" large
    ;;
  *) exit 2 ;;
esac
