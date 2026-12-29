# Owner-only migration metadata inventory (OFF)

No export, file download, secret extraction, provider call, data migration,
startup write or production action. `WOKKER_MIGRATION_DATA_INVENTORY_ENABLED=1`
is separately controlled. Existing desktop owner portal same-origin keyed
cookie is required; no bearer, mobile, guest, HR or territory access. Session
is checked read-only before and after the scan without touching last_used_at
or returning account rows. POST /api/admin/migration/data-inventory, body {},
existing desktop X-Wokker-Portal: admin header. No arbitrary path input.
The only filesystem source is fixed /data; verified Linux mount required.
No file names, filenames, file content, file hash, secret, uid, absolute path,
or exception detail is returned. Only aggregate directory/file/byte counts
and fixed classes: uploads, nested sales uploads, operational markers, other.
No regular file is opened; directory fd-relative O_NOFOLLOW, nested mount
and device checks, symlink/special/race/error/limit counts. Results incomplete
when anything is skipped, a non-default DATA_DIR exists, or traversal is
bounded. Missing/unverified mount returns unknown counts (null), not zero.
Logical/allocated byte sums are per entry (hard links may inflate; allocated
bytes are filesystem metadata estimate), not an atomic snapshot. Source
changes may occur while scanning. One in-flight scan, 200000 entries, depth
32, ~3s traversal budget / bounded HTTP wait; blocked OS calls remain limited
to one worker. No background scan. Turn OFF after approved preflight.

## Actual source connection preflight (no production command run here)
Supabase Dashboard → Connect → Session pooler → View parameters. Copy only
verified hostname, port 5432, database/user identifier (no password in chat).
Direct DB endpoint may be IPv6; shared session pooler supports IPv4, no paid
IPv4 add-on required. Verify from the approved Russian VPS before any dump.
Do not invent aws-0/aws-1 hostname or substitute public API credentials.
Download pinned provider CA through official Database settings. The following
is a reviewed command template, not an automatic migration script:
```sh
# Exact verified host and local trusted CA path only, no secrets.
getent ahostsv4 "$VERIFIED_POOLER_HOST"
openssl s_client -starttls postgres -connect "$VERIFIED_POOLER_HOST:5432" \
  -servername "$VERIFIED_POOLER_HOST" -verify_hostname "$VERIFIED_POOLER_HOST" \
  -verify_return_error -CAfile "$VERIFIED_PROVIDER_CA" -brief </dev/null
# Separately authorized owner enters DB password at terminal prompt (-W),
# never argv, shell history, chat, exported env or GitHub.
psql -X -W -v ON_ERROR_STOP=1 \
  "host=$VERIFIED_POOLER_HOST port=5432 dbname=$VERIFIED_DB user=$VERIFIED_SESSION_ROLE sslmode=verify-full sslrootcert=$VERIFIED_PROVIDER_CA connect_timeout=5" \
  -c "BEGIN READ ONLY; SELECT current_database(),session_user,current_setting('server_version'),(SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()); ROLLBACK;"
```
Only after separately approved quiescence, source closure/TOC/ACL plan,
disk and independent restore readiness may logical PG17 dump be read directly
from the approved Russian VPS using session pooler TLS and streamed into
client-side encrypted staging. Use explicit approved app schema closure, keep
owners/ACL and reviewed normalization manifest; no real dump command runs here.
Do not transmit runtime credentials or use Dot cloud/Library as intermediary.

## Independent RF encrypted /data route (plan, not implementation)
Amvera's documented Data tab allows authorized download; daily backups retain
only two days and no instant consistent snapshot of ordinary app is promised.
Current /data manifest must be reconciled with DB attachments and final source
provider ledgers after quiescence; don't assume all files should migrate,
and don't discard durable unknown attempt markers. External SSH22 is not
assumed reachable. Prefer explicit, reviewed one-shot source Amvera exporter
to a private Russian-region Object Storage bucket via outbound HTTPS, then
the Russian VPS downloads ciphertext via outbound HTTPS. Source-to-bucket
export is a separate feature/release and user approval, NOT this diagnostic.
No public signed links, no browser session or runtime credential copy.
- Owner separately authorizes private bucket, RF region, retention/backup
  budget and short-lived scoped upload credential (only create unique object/
  multipart upload at approved prefix, no read/delete/overwrite existing
  versions); destination has separate limited read access to verified object.
  Use TLS-verified endpoints and private bucket, explicit versioning and
  Object Lock retention compatible with cost; credentials kept in approved
  secret channel, never printed, no broad service admin.
- Client-side encrypt at source to offline/independent public age recipient;
  private decryption key separately held in approved RF location, not stored
  on source VPS or in Dot cloud. Bind exact archive bytes and manifest hashes,
  file sizes/ownership/mode and path safety after quiescence. Upload under
  unique migration ID, verify ciphertext checksum/length/version, no overwrite.
  On insufficient temporary space use reviewed resumable authenticated multipart
  stream, not improvised public file-download endpoint.
- Target downloads only approved encrypted version, verifies digest, decrypts
  into isolated staging (authorized one-time private-key access), verifies
  strict path/manifest/DB attachment links before exposing any live file.
  Independently test restoration and retention, keep backup read/delete roles
  separate; never blindly copy stale PID/locks or reset delivery attempt state.
- All source/target workers frozen until explicit cutover; before new target
  business writes safe rollback to unchanged source, afterwards reconciliation
  or forward recovery only. No deletion until owner approves retention.
- If source exporter unavailable, authorized owner Windows in RF may download
  directly from Amvera UI to a private nonsynced encrypted disk, encrypt and
  upload to same RF private bucket; no remote assistant/cloud download. This
  fallback requires explicit approval because temporary plaintext may exist.

Official references:
- https://supabase.com/docs/guides/database/psql
- https://supabase.com/docs/guides/database/connecting-to-postgres
- https://docs.amvera.ru/common_questions/data.html
- https://yandex.cloud/ru/docs/overview/concepts/region
- https://yandex.cloud/ru/docs/storage/pricing
- https://yandex.cloud/ru/docs/storage/concepts/object-lock

No storage purchase or credential setup performed. Example RF Standard
storage rate from official price example: 2.376 RUB/GB-month + free tier;
100/200/300 GB retained ≈235/473/710 RUB/month before excessive operations or
download traffic. Measure actual /data first; total cost is conditional.
