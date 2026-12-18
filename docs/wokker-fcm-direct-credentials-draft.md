# Direct Firebase credentials (default-off)

No deployment, key provisioning, migration, production credentials, device
registration, external send or notification flags are required to test this
module. The existing workload-identity helper and manual test remain
unchanged. The worker calls this provider only after the startup gates and database
checks; this configuration is not an alternative to production readiness review.

## Conditions for a later explicit rollout

- The transport must live in the approved Amvera runtime and receive a
  designated project secret, not a regular variable, Google user token,
  application APK asset, GitHub secret, key on a shared disk or uploaded file
  in this chat. The explicit local opt-in is the config flag
  `WOKKER_FCM_DIRECT_KEY_ENABLED=1`; the project secret must be injected by the
  operator as `WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON` (raw JSON) or
  `WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64` (strict single-line standard
  Base64 of the original UTF-8 bytes, for Amvera forms that reject quotes).
  Set exactly one: the loader refuses both, even if a configured value is
  empty. Base64 is not encryption and must stay in the secrets vault. Do
  not copy secret values into shell history, screenshots, chat or logs.
- The caller supplies the approved project and exact dedicated
  `wokker-push-<suffix>` sender account; the account and project must match the
  JSON. The existing `wokker-pilot-push` account is also accepted, only for
  project `wokker-62b62` and only when its full email matches the configured
  sender.
  Grant only `cloudmessaging.messages.create` through a project-level custom
  role where supported. No owner/editor/service-account admin rights for the
  sender. Confirm that key creation is allowed; do not lower Google org-policy
  restrictions on key creation. Authenticated HTTPS token exchange still uses
  Google's short-lived OAuth access token; no federation or Cloud Run is needed.
- Confirm deployment access to a protected secret and Google endpoint egress,
  DB snapshots and restore, schema, live consent and one opted-in staff device
  before the first send. Never read or export existing Amvera secrets.
- Wire a separately reviewed, default-off worker with bounded eligible row
  selection, current role/restaurant and opted-in session revalidation, and a
  deterministic account/device delivery policy. Match the exact still-current
  device token immediately before dispatch. Model accepted, rejected and
  ambiguous delivery separately; decide safe retry policy and dedup for HTTPS
  timeout and concurrent replicas. No account IDs, device tokens, names,
  sensitive details, or links in the provider payload or logs.
- Test Schedule, Orders, News, and Medbooks independently, including silent
  Medbooks bootstrap and scanning cadence, dedup/rollback with PostgreSQL,
  publish boundaries, revoked consent and no legitimate recipient starvation.
  A Firebase 200 is provider acceptance, not proof of device receipt.

## Turn off/revoke

Keep employee notification and source flags disabled until a separately
approved rollout. If this path is discontinued or the credential is exposed,
stop the dispatcher, disable/remove the associated Google key or dedicated
account grant, remove the protected Amvera secret, remove the direct-key flag,
and apply the restart required by Amvera through the approved operator path.
Revoke outstanding credentials as applicable and review Google audit logs.
Neither Android OTA nor the APK-signing key is involved.

- [Amvera Secrets](https://docs.amvera.ru/applications/configuration/variables.html)
- [FCM HTTP v1](https://firebase.google.com/docs/cloud-messaging/send/v1-api)
- [Google guidance for managing service keys](https://docs.cloud.google.com/iam/docs/best-practices-for-managing-service-account-keys)

## Диагностика подключения без отправки

После отдельного согласования оператор может поставить переменную этапа
«Запуск» `WOKKER_FCM_VALIDATE_ONLY_ON_STARTUP=1` и применить штатный запуск,
не включая рабочий отправщик. Из проекта используется только ранее сохранённый
секрет в Base64, не обычная переменная. При старте процесса проверка
однократно получает короткоживущий OAuth-токен Google и отправляет неизменяемый
запрос FCM с `validate_only: true` и технической темой. Код не обращается
к рабочей базе и устройствам. Если рабочий отправщик включён, проверка не
стартует. В журнале только фиксированный итог `WOKKER Firebase preflight:`;
ни ключ, ни токен, ни ответ провайдера не выводятся. После проверки снимите
флаг; иначе она повторится при следующем запуске. Успех подтверждает доступ
к FCM HTTP v1 из контейнера, а не доставку на телефон.
