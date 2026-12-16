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

## Recommended protected feed: same Wokker origin

Prefer https://wokkeruser.ru once the server/client change is reviewed. A second
hostname needs DNS/TLS and separate auth; never forward native credentials to it.

- GET /api/wokker/native/v1/updates/latest returns package, version, byte
  length, hash, and optionally a detached manifest signature. GET
  /api/wokker/native/v1/updates/apk/<version> accepts only a known immutable
  version identifier. No client-supplied paths or URLs.
- Both routes return 404 by default. Require WOKKER_NATIVE_ANDROID_UPDATE_ENABLED=1,
  trusted portal host and enabled native Android; then _native_user revalidates
  staff and session. Intersect staff with a separate nonempty
  WOKKER_NATIVE_ANDROID_UPDATE_LOGINS allowlist on each request, even with
  ALL_STAFF=1. Never silently widen ordinary staff access or use portal cookies.
- Send bearer only to exact same-origin URLs, without redirects, query strings,
  or logging. Use private/no-store caching. Stream bounded bytes from a private
  read-only artifact mount or authenticated server-side storage; no public APK
  route. Separate the immutable file store from application restart/deploy.
- Validate and upload immutable APK first. Change metadata pointer atomically
  afterwards. Removing a pointer does not downgrade installations.
- If signed metadata is required, verify a detached signature over canonical
  package/version/hash/size/channel/expiry bytes with a separate pinned public
  key before parsing. Never give the feed access to the APK signing key.
- Test default OFF, wrong host, anonymous, invalid/expired/revoked tokens,
  unlisted staff including when ALL_STAFF=1, eligible leaders, missing artifacts,
  headers, exact stream and unchanged unrelated routes. On emulator, test
  no cross-origin requests, bad digest/cert/signature, denial/cancel/retry and
  successful Android install with a retained enrollment.
