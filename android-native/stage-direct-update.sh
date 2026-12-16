#!/usr/bin/env bash
# Offline owner-side signing only. No upload, automatic key creation, or network request.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
: "${WOKKER_ANDROID_PILOT_UPDATE_ORIGIN:?Supply the approved corporate HTTPS update origin}"
: "${WOKKER_ANDROID_VERSION_CODE:?Supply the next approved version code}"
: "${WOKKER_ANDROID_VERSION_NAME:?Supply the approved version name}"
: "${WOKKER_ANDROID_SIGNING_CERT_SHA256:?Supply the approved permanent public fingerprint}"
: "${WOKKER_ANDROID_SIGNING_KEYSTORE:?Supply the local protected keystore path outside source}"
: "${WOKKER_ANDROID_SIGNING_KEY_ALIAS:?Supply the alias}"
: "${WOKKER_ANDROID_CANDIDATE_DIR:?Supply a new absolute output path outside source}"
: "${WOKKER_ANDROID_RELEASE_EXPECTED_COMMIT:?Supply verified source commit SHA}"
[[ "$WOKKER_ANDROID_SIGNING_CERT_SHA256" =~ ^[a-f0-9]{64}$ ]]
[[ "$WOKKER_ANDROID_RELEASE_EXPECTED_COMMIT" =~ ^[a-f0-9]{40}$ ]]
[[ "$(git rev-parse HEAD)" == "$WOKKER_ANDROID_RELEASE_EXPECTED_COMMIT" ]]
git diff --quiet HEAD
[[ "$(git status --porcelain --untracked-files=normal)" == "" ]]
[[ "$WOKKER_ANDROID_PILOT_UPDATE_ORIGIN" =~ ^https://[a-z0-9][a-z0-9.-]*\.[a-z]{2,63}$ ]]
host="${WOKKER_ANDROID_PILOT_UPDATE_ORIGIN#https://}"
case "$host" in *.invalid|*.test|*.example|example.*|*.example.*) echo 'Test or placeholder origin prohibited.' >&2; exit 1 ;; esac
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
test -n "$sdk"
tools="${ANDROID_BUILD_TOOLS:-$sdk/build-tools/35.0.0}"
src="$(realpath "$(git rev-parse --show-toplevel)")"
key="$(realpath "$WOKKER_ANDROID_SIGNING_KEYSTORE")"
out="$(realpath -m "$WOKKER_ANDROID_CANDIDATE_DIR")"
[[ "$WOKKER_ANDROID_CANDIDATE_DIR" == /* && "$out" != "$src" && "$out" != "$src/"* ]]
[[ "$key" != "$src" && "$key" != "$src/"* && -r "$key" ]]
[[ ! -e "$out" ]]
[[ -t 0 ]] || { echo 'Sign only in an interactive trusted owner terminal.' >&2; exit 1; }
bash build.sh
mkdir -m 700 -- "$out"
stage="$(mktemp -d "$out/.stage.XXXXXX")"
trap 'rm -rf -- "$stage"' EXIT
apk="$stage/wokker-$WOKKER_ANDROID_VERSION_CODE.apk"
# apksigner prompts for passwords directly; never put passwords in arguments or environment.
"$tools/apksigner" sign --ks "$key" --ks-key-alias "$WOKKER_ANDROID_SIGNING_KEY_ALIAS" \
  --out "$apk" build/Wokker-Native-Internal-UNSIGNED.apk
cert="$("$tools/apksigner" verify --print-certs "$apk" | awk '/^Signer #[0-9]+ certificate SHA-256 digest:/{print $NF}')"
[[ "$cert" == "$WOKKER_ANDROID_SIGNING_CERT_SHA256" ]]
if [[ -n "${WOKKER_ANDROID_LAST_RELEASE_APK:-}" ]]; then
  bash verify-update.sh "$WOKKER_ANDROID_LAST_RELEASE_APK" "$apk"
else
  [[ "${WOKKER_ANDROID_FIRST_STABLE_RELEASE:-}" == 1 ]] || { echo 'Supply previous APK or explicitly opt in to initial stable version.' >&2; exit 1; }
fi
python3 - "$apk" "$WOKKER_ANDROID_VERSION_CODE" "$stage/latest.json" <<'PY'
import hashlib, json, sys
from pathlib import Path
apk, version, destination = sys.argv[1:]
data = Path(apk).read_bytes()
assert 0 < len(data) <= (80 * 1024 * 1024)
Path(destination).write_text(json.dumps({
    "packageName": "ru.wokker.nativepilot", "versionCode": int(version),
    "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
}) + "\n", encoding="utf-8")
PY
mv -- "$apk" "$stage/latest.json" "$out/"
echo 'Verified candidate staged privately. Nothing was published.'
