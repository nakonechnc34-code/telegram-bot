# Optional owner-only Android v9 OS notification test (not enabled)

This lane uses the installed v9, including its system notification and
immutable tap, without forging a v10 APK or sending a normal News event.
Background returns only the receipt identity; protected tap shows
“Тест уведомления: …” plus the reviewed title of an **already published**
news item. The app's lock screen is generic. No News row, regular outbox,
schedule, order, or medical record is created, edited or sent. No cron.

## Prepare after separate written approval

1. Select a non-sensitive existing News item that the owner's account is
   already entitled to read. Review its exact current title and SHA-256 of the
   exact UTF-8 DB title (not a copy with changed whitespace). Record the ID and
   digest in the owner-controlled pilot environment only. The title itself may
   be shown in the authenticated Android app; review at most 240 characters
   including the test prefix. Do not send application credentials/device
   tokens/service keys in chat, CLI arguments or logs.
2. In a controlled operator environment using the already verified v9/candidate,
   explicitly install optional dependencies from
   `requirements-wokker-release-pilot.txt`. Verify the schema and a reversible
   backup first. Apply `docs/sql/wokker-native-push-pilot.sql` **only if absent**
   (do not change/remove a pre-existing enrollment table), then
   `docs/sql/wokker-android-manual-news-pilot.sql` in the authorized database.
   Deploy this separately reviewed server code only after approval; nothing
   appears on the app or sends automatically.
3. Use dedicated Google workload identity federation or approved attached
   service identity and short-lived ADC with scope
   `https://www.googleapis.com/auth/firebase.messaging`. Grant only
   `cloudmessaging.messages.create` in the exact Firebase project via a custom
   role where supported, or Google's Firebase Cloud Messaging API Admin role
   (no project Owner/Editor). Do not use personal gcloud ADC, a long-lived
   service-account key or an executable credential helper. No provider config in
   source, app, chat or command args. See [FCM HTTP v1](https://firebase.google.com/docs/cloud-messaging/send/v1-api).
4. Keep `WOKKER_WORK_PUSH_ENABLED` and **all** `WOKKER_NOTIFICATION_OUTBOX_*`
   flags OFF. Enable `WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_ENABLED=1`
   for the app-read and operator contexts, set the same values of
   `WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_LOGIN`,
   `WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_NEWS_ID`,
   `WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_TITLE_SHA256` and
   `WOKKER_FCM_PROJECT_ID` for both. Existing Android and protected update
   gates must permit the owner; set `WOKKER_NATIVE_ANDROID_UPDATE_PUSH_ENABLED=1`
   and `WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS` to **exactly** the one owner
   login (never a list). Existing staff update downloads need not change.
   Do not arm a separate release dispatcher. No change to pin/version required.
5. On the one signed-v9 phone, use the existing Wokker owner account (active
   superadmin), opt in explicitly to working notifications in its profile,
   grant Android notification permission and wait for successful registration.
   Log out or opt out on any other enrolled devices; ambiguous registration
   blocks the run even if only one device is v9. Use OS push readiness on a
   GMS/Play Store phone, ideally a separate user/profile without a Google
   sign-in; do not log out the owner's personal account to test it. No-GMS
   device must remain on the ordinary in-app update fallback, without pushes.

## Run: one attempt, not a rollout

Review the exact CLI scope. Do not run a real send without written approval
for this specific attempt.

```sh
python -m utils.wokker_manual_news_pilot_once --login '<approved owner>' \
  --project '<exact FCM project>' --news-id '<reviewed id>' \
  --title-sha256 '<approved exact title SHA-256>'
```

Default is a database read-only preflight, with no ADC or network send. It
prints only a fixed status. After confirming the scope on that phone and
receiving separate send approval, add `--send-confirmed` **once**. It obtains
short-lived workload ADC only after valid preflight, rechecks and atomically
reserves a five-minute receipt, then rechecks the exact receipt before making
one bounded data-only FCM POST to that device. A database lock is never held
during network I/O. A late revocation may race the provider call, but cannot
reveal news: the device rechecks on background receipt and again on tap.
Do not retry after an uncertain provider result. The durable receipt consumes
the quota even on timeout (one attempt per News ID for this owner, and at most
one attempt per owner in 24 hours). Provider acceptance is not phone delivery.
Verify the actual system notification, then tap before expiry and verify the
explicit test-labelled title. Revocation or a changed title/audience/unpublish
must make the receipt unavailable. If delivery fails, verify locally rather
than opening distribution to employees.

## Disarm / rollback

Set `WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_ENABLED=0` in both contexts and
remove the optional pilot values and ADC authorization. Revoke the owner's
opt-in if requested. Retain the short-lived receipt metadata until the
one-shot quota and investigation have settled. If later removing the pilot
schema, first verify no runtime depends on it; drop only
`wokker_android_manual_news_pilot`. Leave existing release enrollment/update
tables, receipts, artifact pins and staff permissions untouched.
