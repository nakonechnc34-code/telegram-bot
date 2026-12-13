#!/usr/bin/env bash
# Verify eligibility for an in-place update; never writes/reads the signing key.
set -euo pipefail
[[ $# == 2 ]] || { echo "Использование: $0 предыдущий.apk новый.apk" >&2; exit 2; }
export PATH="${JAVA_HOME:+$JAVA_HOME/bin:}$PATH"
sdk="${ANDROID_SDK_ROOT:-${ANDROID_HOME:-}}"
tools="${ANDROID_BUILD_TOOLS:-$sdk/build-tools/35.0.0}"

apk_identity() {
  local data
  data="$("$tools/aapt" dump badging "$1")"
  [[ "$data" =~ package:\ name=\'([^\']+)\'\ versionCode=\'([0-9]+)\' ]] || return 1
  printf '%s %s\n' "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"
}
cert() {
  local data digest
  data="$("$tools/apksigner" verify --print-certs "$1")"
  digest="$(printf '%s\n' "$data" | awk '/^Signer #[0-9]+ certificate SHA-256 digest:/{print $NF}')"
  [[ "$digest" =~ ^[a-fA-F0-9]{64}$ ]] || return 1
  printf '%s\n' "$digest"
}
old="$(apk_identity "$1")"
new="$(apk_identity "$2")"
read -r old_package old_version <<< "$old"
read -r new_package new_version <<< "$new"
[[ "$old_package" == "ru.wokker.nativepilot" && "$old_package" == "$new_package" ]] || {
  echo 'Пакет Wokker не совпадает.' >&2; exit 1;
}
(( new_version > old_version )) || { echo 'Новой сборке нужен больший versionCode.' >&2; exit 1; }
old_cert="$(cert "$1")"
new_cert="$(cert "$2")"
[[ "$old_cert" == "$new_cert" ]] || { echo 'Сертификаты не совпадают: обновление поверх невозможно.' >&2; exit 1; }
[[ -z "${WOKKER_ANDROID_SIGNING_CERT_SHA256:-}" || "$new_cert" == "$WOKKER_ANDROID_SIGNING_CERT_SHA256" ]] || {
  echo 'Сертификат не соответствует закреплённой подписи Wokker.' >&2; exit 1;
}
printf 'Обновление Wokker: %s → %s, подпись совпадает.\n' "$old_version" "$new_version"
