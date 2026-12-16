# Leadership update pilot: release gates

1. Keep #389 draft and offline until a verified Wokker-owned HTTPS origin exists.
   The current portal path /updates/android/latest.json returned 404 on December 16;
   it is not an update service. A placeholder or test endpoint must not be used.
2. Keep the stable signing key in owner-controlled storage and an independently
   tested encrypted backup. Do not copy the private key to GitHub, CI, chats,
   hosting, or the portal. Get only the public signing-certificate fingerprint
   for independent pinned verification. A leadership seed signed with a disposable
   key cannot receive future stable updates.
3. Build from the reviewed source commit and run stage-direct-update.sh on a
   trusted terminal. Inputs are in the script. Supply a higher version code,
   a Wokker-owned origin, and the previous stable APK for every later release.
   The first stable build requires explicit bootstrap. This script makes no
   production changes and cannot publish anything.
4. Isolate hosting from application deploy and auth. Separate owner-only upload
   and publication, versioned APKs, and an atomic replacement of latest.json.
   Staff-only artifact access needs an actual policy (e.g. managed private
   network or authenticated native downloads) before publishing. Do not embed
   credentials in the APK. Current prototype uses fixed-origin anonymous HTTPS
   GET; it cannot truthfully claim staff-only download protection on a public host.
5. The APK signature is the cryptographic installation authorization and is
   checked against the installed signer; the JSON is presently unsigned and its
   transport relies on HTTPS. If separate manifest signatures are required,
   implement and test verification with a pinned public manifest key first.
   Do not claim signed metadata in the current draft. The metadata includes the
   SHA-256 and exact length of the signed APK.
6. Activation requires endpoint verification and a physical-phone check:
   one-time replacement of an old disposable-key build, second higher-version
   candidate downloaded in-app, Android confirmation and restored enrollment.
   Neither public hosting nor permanent signing has been performed.
