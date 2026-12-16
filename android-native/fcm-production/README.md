# Optional signed Android APK path (not a release)
The normal manual build is unchanged and remains the no-provider fallback.
This separate Gradle build uses the same Wokker package, update authority,
origin, secure session vault and signed APK verification as the manual build.
It is unsigned in CI. Do not copy the default CI version into production.
A future candidate must set the established version name, higher versionCode,
and be signed with the same existing owner-held key. A different key cannot
update the installed Wokker APK.

No project is required to compile. With no bundled config, FCM stays off and
the permission action is not shown. In the future Wokker's owner can register
the Android package in a Wokker-owned Firebase project and configure FCM
HTTP v1 for a scoped pilot. The only approved client asset has public keys
appId (Firebase Android app ID), senderId (project number), projectId and
publicApiKey (Android-restricted if supported). Pass its local path via
-PwokkerFirebasePublicConfig; never put the sender identity credential in
this JSON, the repository or the APK. Sender credential belongs only in
owner-controlled server secrets or federated workload identity.

For a real release, exercise a single authorized account and an opt-in
phone with Google Play services and Play Store before expanding. Prefer a separate clean test device or profile with working services but no signed-in Google user; do not sign the owner out of a personal account for this test. Also verify an Android device without, or with deliberately disabled, Google Play services uses only in-app fallback. Verify permission denial,
missing Google services, background + tap, same signed update, opting out,
logout, revoked role and obsolete version. Do not send live events from CI.
FCM payload is strictly data-only and carries neither account data nor URL.
After receipt Android checks existing protected release metadata; the
non-exported notification activity delegates to a fresh authenticated
in-app check, and only the system installer can finish installation.
