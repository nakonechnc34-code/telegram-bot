# Direct Android update pilot

This is disabled in ordinary builds. Only a separate test build sets
`WOKKER_ANDROID_PILOT_UPDATE_ORIGIN` to an isolated HTTPS DNS origin with a
trusted certificate. No server, release key, or publishing step is supplied.
Never configure production until staged validation and separate approval.

Serve GET /updates/android/latest.json (no redirects), for example
`{"packageName":"ru.wokker.nativepilot","versionCode":102,"size":1234567,"sha256":"<64 lowercase hex characters>"}`.
Serve the signed, monolithic APK at /updates/android/wokker-102.apk.
Publish the archive before changing the metadata atomically. Use a uniquely named
APK for every build; do not overwrite prior artifacts.

To validate on an isolated device: build version codes 101 and 102 and sign
both with a single disposable test key. Start version 101 with a synthetic
account. Open Profile → Проверить обновления, confirm download, and consent to
Android's source permission if asked. Retest a download and tap Установить.
Cancel the system installer once and confirm 101 still works, then confirm
installation of 102 in the system installer. Verify 102 is installed and the
existing synthetic account session survives without logging in again. adb may
install the initial build or read the installed version, but it does not install
the update in this scenario.

Separately test stale metadata, truncated data, wrong digest, wrong certificate,
wrong package, download failure, redirection and denial of source permission.
All must avoid presenting an install action. Do not copy real credentials,
reuse test signing keys for release, or place permanent signing keys in Git.
