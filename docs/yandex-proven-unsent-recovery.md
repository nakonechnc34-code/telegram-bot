# Same-day proven-unsent Yandex report recovery (OFF)

This lane does **not** retry arbitrary `attempted` rows, individual reviews, or the ordinary worker. A missing receipt is not evidence that a provider upload was never called. Operator must independently prove exact pre-upload failure (e.g. same-session SQL statement order plus exact application logs), obtain owner approval, and bind only those exact originals.

## Order of operations
1. Release code OFF after exact functional CI. Verify current application readiness and normal worker.
2. Separately authorize the operator DDL `docs/sql/wokker-yandex-proven-unsent-recovery.sql`. Verify exact PG17 operator role, unchanged storage membership, no table prior to DDL, and runtime attestation after. Do not apply DDL before the compatible code is live. Do not grant the runtime additional permissions.
3. Independently validate evidence for each original kind, exact original schedule/date/revision/target/period and current owner. Compute separate SHA256 commitments to the verified pre-upload log evidence; store the evidence in the authorized operator's private audit records. Never use a placeholder/random hash or merely missing receipt. Keep the original `attempted` dispatch and receipt untouched.
4. Only when specifically authorized, set `WOKKER_YANDEX_REPORT_RECOVERY=1` and `WOKKER_YANDEX_REPORT_RECOVERY_SCOPE` to exact JSON with these fields:

```json
{
  "owner_id": "<current exact integer>",
  "schedule_id": "<original UUID>",
  "revision": "<original UUID>",
  "report_date": "YYYY-MM-DD",
  "scheduled_at": "<original ISO-8601 with offset>",
  "chat_id": "<original negative integer>",
  "topic_id": "<original positive integer >1>",
  "not_before": "<actual approved ISO-8601 instant>",
  "until": "<ISO-8601 instant, same Moscow day, <=2h from not_before>",
  "evidence": {"ratings":"<independent SHA256>", "overview":"<independent SHA256>"}
}
```

Numbers above are explanatory placeholders and must be actual JSON integers. Evidence includes only explicitly proven unsent kinds (one or both); no wildcards and no group rerouting. The lease is same day and cannot extend to tomorrow. No source authorization or collection setup is implied by these flags.
5. Owner opens existing admin ratings page, selects exact existing schedule, opens recovery panel and chooses one kind. Preview requires that today's Vendor-only schedule, owner, revision, target and source remain verified; rating uses the genuine <=90-minute complete snapshot (14 network and 6 territory forecasts), overview uses the exact complete current-day all-service period (not a fabricated scan). Card prominently marks original scheduled time and actual source observation time. No source data timestamp is altered. Inspect the exact preview and explicitly confirm only that card. Each kind is independent.
6. Send claim is committed before the provider call. If successful, the new ledger records validated Telegram receipt. The original dispatch remains attempted with null receipt. An attempted or unconfirmed recovery, lost claim-commit acknowledgement, or provider ambiguity must **never** be retried automatically or manually using this lane. Only an in-flight same-process confirmed pre-upload SQL lock/statement failure may have a bounded retry with exact fresh revalidation. Changed source/digest or expired grant stops.
7. After approved attempts/expiry set flag OFF. Keep the ledger and original evidence; never delete/re-open claims. Verify ordinary reviews and schedule unchanged. Production verification and actual Telegram delivery require separately authorized operator action; synthetic CI does not establish them.

No migration runs at application startup. No automatic backfill, no Maps recovery, no change to legacy correction path.
