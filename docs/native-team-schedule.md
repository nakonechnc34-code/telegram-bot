# Native Android team schedule (off by default)

- Protected route: `POST /api/wokker/native/v1/team-schedule`. Standard native
  access token only, on the portal host and within the native-login policy.
- Capability: `team_schedule` in both `workspace.modules` and `home.tiles`
  for approved supervisors, independent of the existing personal-week and
  mobile-web controls.
- Runtime gate: `WOKKER_NATIVE_ANDROID_TEAM_SCHEDULE_ENABLED=1`, with native
  authentication already configured and the existing valid publication start.
  The flag defaults off; this change does not set it or change deployments.
- Body `{}`: `{"restaurants":[{"key":"example","name":"Example"}]}`.
- Body `{"restaurant":"example","week":"current"}` or `"next"`: same
  safe published-week projection as mobile web: restaurant name, server's
  Moscow date `today`, seven `days` carrying `date` and `shifts`.
  `null` = no visible publication, `[]` = published without shifts.
  Each shift exposes only `employee`, `position`, `start`, `end`.
- TU: active assigned restaurants only. HR/РП/superadmin: active network.
  Office/closed restaurants and unsupported roles stay excluded. Session,
  role, login and restaurant ownership are rechecked on reads.
- No attendance facts, schedule writes, session touch, new tables or migrations.
  This preparation does not include APK, iiko, Supabase or production changes.

## Integration candidate 1.0.4 (15)
On the draft integration branch, `Optional Android FCM packaged build` builds an unsigned candidate from the exact PR head:
```sh
gradle --no-daemon -p android-native/fcm-production -PwokkerAndroidVersionCode=15 -PwokkerAndroidVersionName=1.0.4 assembleRelease
```
The compatibility build has **no Firebase configuration or signing key**. It is not an OTA release or an installable replacement for v14. The CI records version, source commit and SHA-256 without publishing the APK. For a release, the owner supplies the approved public Android Firebase parameters via the existing local signing process; verify its signature against the installed v14, and test updating in place (session, notifications, offline and role-specific navigation). Never commit signing material or private credentials.

The native team screen shows **published planned shifts only**. It neither requests nor infers iiko attendance; producing the same fact/plan view as the PWA is a separate restricted native integration. No production flag or update manifest is changed by this PR.
