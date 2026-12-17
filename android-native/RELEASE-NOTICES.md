# Android release discovery and future notification transport

The client only probes the existing protected release endpoint after it has a
server-validated workdesk and an active bearer. It does this on launch/resume
with a five-minute per-session throttle. A failed, denied or absent release
does not advertise a new APK. When shown, the Home action rechecks the endpoint,
opens the existing in-app updater, then requires Android installation approval.
No changes are made to release authorization or the installed key/package pins.

Push delivery is not wired or enabled. The current native build invokes aapt2,
javac and d8 directly, so adding Firebase dependencies entails reproducible AAR
and manifest/resource merging (or a dedicated Gradle app configuration). An
official Firebase project must be selected and staged after approval, with
sender credentials kept on the server only. See Firebase Android setup:
https://firebase.google.com/docs/cloud-messaging/android/get-started
and Android notification permission:
https://developer.android.com/develop/ui/compose/notifications/notification-permission

Before shipping push: authenticated per-install registration with opt-in,
same account/session ownership and existing release audience, revocation on
logout and permission loss, no global topic, no URL or credentials in the
payload, short retention and once-per-version delivery. An internal signal is
only a hint and must revalidate with the fixed HTTPS origin. A background
receiver must revalidate before posting; its immutable PendingIntent must route
inside the app without accepting a URL. Require Android 13+ notification
permission through a clear user action, handle missing Google Play services,
and exercise opt-out, stale/duplicate events and installation on physical
phones before enabling push for employees.
