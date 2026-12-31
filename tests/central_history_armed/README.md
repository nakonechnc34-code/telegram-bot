# OFF · real one-owner private archive proof (explicit armed operator)

No production registration, external provider, public listener or source write.
The operator must obtain **fresh separate explicit owner consent**, verify the
current authoritative owner and the exact prior #958 file proof, then generate
a root-owned 0600 **private** manifest. Do not construct it or run the armed
command based on a CI success. The restored registry is a snapshot, not an
independent proof of current central permissions. Its single owner-role check
runs after the exact source identity guard, within the same read-only PG
transaction as the unchanged #958 classifier. No old password hash or login
name is read/copied or transferred. Only the one previously approved point/day
file group aggregate can be materialized, not iiko-certified/live.

## Private manifest shape (all examples below are placeholders; never put the actual manifest in GitHub or chat)

```json
{
  "version": "closed-archive-owner-v1",
  "authority": {
    "principal": "<approved stable numeric principal (JSON integer)>",
    "current_owner_verified": true,
    "owner_authority_receipt_sha256": "<independently reviewed current role receipt>",
    "consent_receipt_sha256": "<fresh owner consent receipt>",
    "checked_at": "<ISO timestamp with timezone>",
    "expires_at": "<ISO timestamp with timezone, max 30 min after check>"
  },
  "source": {
    "socket": "<exact previously verified protected local Unix socket directory>",
    "data_dir": "<exact previously verified protected PG data directory>",
    "port": "<exact previously verified local port (JSON integer)>",
    "db": "<exact verified database>",
    "role": "postgres",
    "version": "<exact PG17 version number as string>",
    "system_id": "<exact verified system identifier as string>",
    "source_identity_receipt_sha256": "<independently reviewed prior source identity receipt>"
  },
  "proof": {
    "plan": "<existing root600 #958 private plan with explicit approved_key>",
    "plan_sha256": "<exact approved plan receipt>",
    "zip": "<existing exact protected file archive>",
    "zip_sha256": "<independent prior complete archive receipt>",
    "source_manifest_sha256": "<independently verified prior manifest receipt>",
    "expected_files": "<approved archive member count (JSON integer)>",
    "prior_independent_catalog_verified": true
  }
}
```

The operator checks every field against the **existing approved private
evidence**, including exact source socket/port/data dir/system ID, currently
verified owner binding and only the previously approved historical file-only
point/day. The independent receipts and external manifest SHA must come from
the consent/review process, never self-asserted or generated from whatever
happens to be connected. If any prior receipt is unavailable, mismatch, stale,
not current, or source owner record fails, HOLD. No key/day/status selection
from browser input. Original #958 actual operator/parser/classifier is not
altered; the extra owner predicate is fixed, no arbitrary SQL or DSN CLI.

## Operator command (only after separate authorization)

Reuse the previously verified #963 private source-build state and public
objects. Prepare a **new private checkout**, no GitHub token. The exact
reviewed head of this PR, #966, #964, #965, and #963's AUTH and PORTABLE
public source SHAs must exist. (No actual data/credentials in Git.)

```sh
REV=<exact-reviewed-head>
git init -q private-armed-source
cd private-armed-source
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 \
git -c credential.helper= fetch -q --no-tags --depth=1 https://github.com/nakonechnc34-code/telegram-bot.git "$REV" \
  6d8bdf865840901a5e172ee8e0f388fc56e533fd \
  b1fff8240fe9a9fed96bae13be64dde287be0ff6 408b20749588421b05079c34875a5da818aff93f \
  c38418a3a908f80a6838cb773ed09adb0ed46704 362a7bbef172778c4fbb62618fc9967838f45ade
git checkout -q --detach "$REV"
sudo unshare --net -- python3 -I tests/central_history_armed/entry.py --armed "$STATE_963" "$REV" "$PRIVATE_ARM_MANIFEST" "$EXTERNALLY_APPROVED_MANIFEST_SHA"
```

Fill these shell variables privately on the verified target, not in this repo.
The operator CLI accepts **no source override, SQL, filter, DSN or password**.
Root-only private pin, no host swap, real TTY, independent local Docker
26.1.5 / Compose 2.26.1, verified prior receipt/config IDs/headroom are
mandatory. No installation, image downloads, DNS/port changes or host
configuration changes. On any failure stop, never loosen the binding.

The **owner personally enters a NEW temporary pilot password** in the hidden
local terminal twice at setup, then once at private native login. This is
not the existing WOKKER password and not a separate public Sales account.
It is an isolated central-pilot account mapped to the approved real owner
principal solely for this short window, with empty new sessions. Use a trusted
direct operator TTY with no secret capture, screenshots, echo, clipboard or
chat. Browser-only/agent-transcribed password input is not supported. If an
actual private terminal cannot be given to the owner, HOLD.

The only real archive payload emitted is inside the local UID-checked private
HTTPS connection on the canonical central host/SNI. The local client checks
the exact approved amount and proof label in memory, emits only pass/HOLD
markers (no numerical value, name, key, revision, cookie or hash), verifies
logout and stale-session denial, and shuts down the one-use local pilot.
Separate tmpfs PG17 contains one verified archive-only row; writer login
revoked after one insert, reader restricted to fixed view, auth store receives
only the new ephemeral verifier in memory. No other module/container access.
No app, browser or public Sales website opened. This is a true limited
operator HTTP proof, not the production dashboard, not a cutover.

Cleanup exact named pilot objects only; do not remove or change any earlier
protected restore, archive or #963 images. Interrupted/expired pilot denies
new requests and must be cleaned by its exact invocation labels/IDs; never
prune. Success is **ARMED_ARCHIVE_OWNER_PILOT_OK** after local native session
revoked and specific pilot containers/volumes removed. Any other result is
HOLD, no promotion or automatic release. Actual mode has not been run by
development/CI. Synthetic CI uses the same armed verifier/runtime/hidden TTY
path with a generated workbook and generated new temporary password; no real
secret, source or archived value.
