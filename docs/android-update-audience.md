# Android update audience

By default, the separate WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF setting is
unset. The route retains its named WOKKER_NATIVE_ANDROID_UPDATE_LOGINS
behavior. After explicit rollout approval, setting it to exactly 1 allows every
currently eligible native Android account with an active bearer session.
It does not create accounts, extend native pilot access, admit secret guests or
terminated users, or alter rights elsewhere. There is no wildcard allowlist.

The native Android and update service switches, exact version/digest pin,
private artifact, and two-concurrent-read, 2 MiB limits still apply. Under
load, the two occupied slots cause an authenticated request to get 503; retry
manually later. No automatic broad retries were added. The switch is reversible;
remove it to return to the named update allowlist. Roll back the audience
switch alone rather than changing the file or pin. No client rebuild needed if
the installed client already contains the native updater.
