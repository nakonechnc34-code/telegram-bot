# Isolated FCM build feasibility probe

This is not a distributable Wokker APK. Its application ID ends in
`.fcmprobe`, it cannot update Wokker, and the normal bash and Windows APK
builders do not include this directory. Nothing calls Firebase initialization
or registers a device. No account, config file, credentials or signing key are
needed to compile. FCM auto-init and analytics collection are disabled;
FirebaseInitProvider and notification permission are absent. Do not start a
staff pilot on this build.

CI compiles the service and explicit FirebaseOptions adapter with Gradle 8.9,
AGP 8.7.3, JDK 17, Android SDK 35 and the pinned Firebase Messaging 24.1.0
dependency. The probe does not test FCM delivery, installation on a phone,
or compatibility of a future production Gradle artifact with the established
signed update channel.

Next contract: after explicit user opt-in, register only for the current
authenticated Wokker session/device, independently gate sender access and
expiry on active session + role, remove tokens during logout/revocation, and
revalidate the fixed same-origin manifest on receipt and click. Only a scoped
release notification may be posted, never using a transport-provided URL or
credentials. The protected APK signer/version checks and Android installation
confirmation remain unchanged.
