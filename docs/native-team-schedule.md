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
