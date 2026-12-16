# Direct Android update pilot

This is disabled in ordinary builds. Only a separate test build sets
`WOKKER_ANDROID_PILOT_UPDATE_ORIGIN` to the trusted Wokker portal origin. Production remains off until a separate
approval. CI uses a disposable loopback certificate and mock account. No
release key, production artifact, or publishing step is supplied.
Never configure production until staged validation and separate approval.

Serve GET /api/wokker/native/v1/updates/latest (no redirects), for example
`{"packageName":"ru.wokker.nativepilot","versionCode":102,"size":1234567,"sha256":"<64 lowercase hex characters>"}`.
Serve the signed, monolithic APK through GET /api/wokker/native/v1/updates/apk/102.
Stage the verified versioned APK before changing the trusted version/digest pin.
Use a uniquely named APK for every build; do not overwrite prior artifacts.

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

The native pilot bearer is used only on the fixed portal origin. Server-side
UPDATE_ENABLED and a nonempty explicit UPDATE_LOGINS allowlist are required in
addition to existing pilot auth. The full names are
WOKKER_NATIVE_ANDROID_UPDATE_ENABLED and WOKKER_NATIVE_ANDROID_UPDATE_LOGINS.
WOKKER_NATIVE_ANDROID_UPDATE_DIR points to a dedicated private directory outside
all static paths. A read-only mount can be used, but the file is untrusted even
if the platform only provides writable Data. No writable latest.json is used.
WOKKER_NATIVE_ANDROID_UPDATE_PIN must be configured independently on the service
in a single variable: VERSION:lowercase_64_hex_sha256. Check the owner-signed
APK offline; upload wokker-<version>.apk first, verify the upload, then change
the pin as one operator action. Per request the service hashes up to 2 MiB and
serves only the immutable byte snapshot that matched the pin. Missing, stale
or replaced artifacts fail closed. Two simultaneous reads are allowed.
Keep prior version files intact. Disabling the update flag stops downloads;
it does not downgrade an installed app. Updating to a new version uses a new
higher versionCode, immutable filename and new trusted pin.
The signed APK is checked against the installed signer; JSON relies on same-origin
HTTPS and restricted access, it is not separately signed in this draft.
No production flag, paths, allowlist or keys were set.
