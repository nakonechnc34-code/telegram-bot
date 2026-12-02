# WOKKER CONTROL — email report delivery

## Deployment configuration

Set the following environment variables in the deployment's secret/settings store, never in the repository or a browser form:

| Variable | Meaning |
| --- | --- |
| CONTROL_SMTP_HOST | SMTP provider hostname |
| CONTROL_SMTP_PORT | 465 for implicit TLS, 587 for STARTTLS unless provider specifies another port |
| CONTROL_SMTP_MODE | ssl (default) or starttls |
| CONTROL_SMTP_USER | Dedicated sender account |
| CONTROL_SMTP_PASSWORD | Provider credential / application password |
| CONTROL_SMTP_FROM | Verified sender mailbox |

Use a verified sender and SPF/DKIM/DMARC appropriate to the provider. TLS certificate verification is always enabled. A configured status means variables are present, not that the provider has accepted a message.

## Operation

- Only desktop super administrators and HR with CONTROL access can configure recipients. Confirm that recipients are authorized to retain and forward attachments outside CONTROL.
- Disabled by default. Enabling does not backfill completed audits. A transactionally created outbox item is deduplicated by check, revision and recipient.
- Recipient rules support all restaurants, a single restaurant, a territory manager's restaurants, and a type filter. A recipient matching multiple rules receives one copy per revision. Disabled/closed/office restaurants and changed revisions are rechecked before delivery. Removing routing cancels queued deliveries; re-enabling does not revive cancelled items.
- The worker checks for new items about every two seconds. Delivery is separate from audit completion. Missing configuration leaves new items queued if routing was enabled. Set up and verify the mail service before enabling routing.
- The email uses one PDF attachment, escaped HTML plus plain text, and a protected link. The existing operational PDF renderer uses current report evidence and the same restaurant's comparison history; cross-network ranking is deliberately omitted in email attachments to limit disclosure. Receipts and correction photos are never included. No auditor identity field is exported.
- PDFs over 15 MiB or reports exceeding existing photo limits are marked failed; no misleading "full report" mail is sent.
- SMTP acceptance is not proof of inbox delivery. Definitive transient failures retry up to five times; ambiguous acceptance or interrupted sending is marked unknown instead of risking an automatic duplicate. Review the delivery journal to investigate failures or uncertain delivery. An already sent attachment cannot be revoked remotely.
- The current implementation has no bounce webhook or manual resend button. Live credentials, deliverability and physical mailbox rendering must be verified before production activation.

## Verification

Run the Python and CONTROL PostgreSQL suites and Chromium settings regression. Tests use mock SMTP only, never real recipients.

## Completion latency

Mobile receipts are uploaded and validated before final submission; unfinished receipts are isolated per executor and cannot be viewed in the completed receipt registry. Completion atomically promotes the selected draft receipt, preserves the existing receipt on resubmission, removes temporary receipt rows, and enqueues mail transactionally. Older clients can still submit a receipt directly. The UI acknowledges the committed report before refreshing its history. The mail worker fetches evidence in a bounded batch and performs PDF preparation and SMTP off the event loop. Logs include only elapsed milliseconds, whether a staged receipt was used, and SMTP status. Actual production latency must be measured independently; neither a successful audit nor SMTP acceptance guarantees inbox delivery.
