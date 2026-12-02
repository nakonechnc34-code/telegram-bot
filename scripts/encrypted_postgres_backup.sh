#!/usr/bin/env bash
# Optional encrypted PostgreSQL backup/restore using the standard age format.
# Run on a trusted Linux host with age installed. Decrypted temporary files
# require a private, preferably encrypted, local filesystem.
set +x
set -euo pipefail
umask 077

die() { echo "$1" >&2; exit 1; }
[[ "$#" -ge 1 ]] || die "Specify backup or restore"
mode="$1"
shift
case "$mode" in
  backup) [[ "$#" -eq 0 ]] || die "Backup takes no positional arguments" ;;
  restore) [[ "$#" -eq 1 ]] || die "Restore requires an encrypted archive"
           [[ "${CONFIRM_DISPOSABLE_RESTORE:-}" == YES ]] || die "Disposable restore confirmation required" ;;
  *) die "Specify backup or restore" ;;
esac
for tool in age realpath stat mktemp; do
  command -v "$tool" >/dev/null || die "Required encrypted backup tool missing"
done
: "${BACKUP_DIR:?Set BACKUP_DIR to a private directory outside the checkout}"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
repo_dir="$(dirname -- "$script_dir")"
directory="$(realpath -m -- "$BACKUP_DIR")"
[[ "$directory" == "$(realpath -ms -- "$BACKUP_DIR")" ]] || die "Backup directory must not traverse symlinks"
case "$directory/" in
  "$repo_dir/"*) die "Backup directory must be outside the checkout" ;;
esac
mkdir -p -m 700 -- "$directory"
[[ "$(realpath -e -- "$directory")" == "$directory" ]] &&
  [[ "$(stat -c '%u:%a' -- "$directory")" == "$EUID:700" ]] ||
  die "Backup directory must be owned by the operator and have mode 0700"

if [[ "$mode" == backup ]]; then
  # Only native age X25519 recipients; reject plugin/SSH recipient types.
  [[ "${BACKUP_AGE_RECIPIENT:-}" =~ ^age1[0-9a-z]{58}$ ]] || die "A native age public recipient is required"
else
  [[ -f "$1" && ! -L "$1" ]] || die "Provide a regular encrypted archive"
  archive="$(realpath -e -- "$1")"
  [[ "$archive" == "$(realpath -ms -- "$1")" ]] || die "Archive must not traverse symlinks"
  : "${BACKUP_AGE_IDENTITY_FILE:?Set a private age identity file}"
  [[ -f "$BACKUP_AGE_IDENTITY_FILE" && ! -L "$BACKUP_AGE_IDENTITY_FILE" ]] || die "A regular age identity file is required"
  identity="$(realpath -e -- "$BACKUP_AGE_IDENTITY_FILE")"
  [[ "$identity" == "$(realpath -ms -- "$BACKUP_AGE_IDENTITY_FILE")" ]] || die "Identity must not traverse symlinks"
  case "$identity" in
    "$repo_dir/"*|"$directory/"*) die "Keep the identity outside the checkout and backup directory" ;;
  esac
  case "$(stat -c '%u:%a' -- "$identity")" in
    "$EUID:600"|"$EUID:400") ;;
    *) die "Identity must be owned by the operator with mode 0600 or 0400" ;;
  esac
  [[ "$(stat -c '%u:%a' -- "$(dirname -- "$identity")")" == "$EUID:700" ]] ||
    die "Identity directory must be private"
fi

work="$(mktemp -d "$directory/.encrypted-postgres.XXXXXXXX")"
trap 'rm -rf -- "$work"' EXIT
export BACKUP_DIR="$work"
if [[ "$mode" == backup ]]; then
  bash "$script_dir/backup_postgres.sh"
  shopt -s nullglob
  dumps=("$work"/*.dump)
  [[ "${#dumps[@]}" == 1 ]] || die "Expected exactly one validated database dump"
  if ! env -u DATABASE_URL -u RESTORE_DATABASE_URL age --encrypt --recipient "$BACKUP_AGE_RECIPIENT" --output "$work/backup.age" "${dumps[0]}" 2>/dev/null; then
    die "Backup encryption failed"
  fi
  [[ -s "$work/backup.age" ]] || die "Encrypted archive is empty"
  chmod 600 "$work/backup.age"
  destination="$directory/$(basename -- "${dumps[0]}").age"
  ln -T -- "$work/backup.age" "$destination"
  echo "Encrypted PostgreSQL backup created."
else
  # age verifies authentication tags, including the final chunk. Never pass
  # partially decrypted output to PostgreSQL, even if a prefix was valid.
  if ! env -u DATABASE_URL -u RESTORE_DATABASE_URL age --decrypt --identity "$identity" --output "$work/restore.dump" "$archive" 2>/dev/null; then
    die "Encrypted backup authentication or decryption failed"
  fi
  bash "$script_dir/verify_restore_postgres.sh" "$work/restore.dump"
fi
