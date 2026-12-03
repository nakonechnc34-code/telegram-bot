#!/usr/bin/env bash
# Local custom-format backup. The dump is not encrypted by this script.
set +x
set -euo pipefail
umask 077

: "${DATABASE_URL:?Set DATABASE_URL to the PostgreSQL connection URL}"
: "${BACKUP_DIR:?Set BACKUP_DIR to a secure directory outside the application web root}"

for tool in pg_dump pg_restore python3 realpath stat; do
  command -v "$tool" >/dev/null || { echo "Required backup tool missing" >&2; exit 1; }
done
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
repo_dir="$(dirname -- "$script_dir")"
directory="$(realpath -m -- "$BACKUP_DIR")"
if [[ "$directory" != "$(realpath -ms -- "$BACKUP_DIR")" ]]; then
  echo "Backup directory must not traverse symlinks" >&2; exit 1
fi
case "$directory/" in
  "$repo_dir/"*) echo "Backup directory must be outside the checkout" >&2; exit 1 ;;
esac
mkdir -p -m 700 -- "$directory"
if [[ "$(realpath -e -- "$directory")" != "$directory" ]] ||
   [[ "$(stat -c '%u:%a' -- "$directory")" != "$EUID:700" ]]; then
  echo "Backup directory must be owned by the operator and have mode 0700" >&2; exit 1
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
temporary="$(mktemp "$directory/.postgres-backup.XXXXXXXX")"
trap 'rm -f -- "$temporary"' EXIT
destination="$directory/postgres-$stamp-${temporary##*.}.dump"
python3 "$script_dir/postgres_cli.py" DATABASE_URL pg_dump --format=custom --no-owner --no-acl --file="$temporary"
if ! pg_restore --list "$temporary" >/dev/null 2>&1; then
  echo "Backup archive validation failed" >&2; exit 1
fi
# Publish only a validated archive, atomically and without replacing existing files.
ln -T -- "$temporary" "$destination"
echo "Backup created in the private backup directory."
echo "Encrypt and transfer to approved off-site storage; verify restoration separately."
