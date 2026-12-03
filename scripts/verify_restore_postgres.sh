#!/usr/bin/env bash
# Restore only trusted archives into an isolated, disposable database.
set +x
set -euo pipefail
umask 077

if [[ "${CONFIRM_DISPOSABLE_RESTORE:-}" != "YES" ]]; then
  echo "Set CONFIRM_DISPOSABLE_RESTORE=YES only for a disposable empty database" >&2
  exit 1
fi
: "${RESTORE_DATABASE_URL:?Set RESTORE_DATABASE_URL for a disposable empty database}"
if [[ "$#" -ne 1 || ! -f "$1" || -L "$1" ]]; then
  echo "Provide a trusted regular backup archive (not a symlink)" >&2; exit 1
fi
for tool in pg_restore psql python3; do
  command -v "$tool" >/dev/null || { echo "Required restore tool missing" >&2; exit 1; }
done
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if ! pg_restore --list "$1" >/dev/null 2>&1; then
  echo "Backup archive validation failed" >&2; exit 1
fi
# Check PostgreSQL's catalogs rather than information_schema's privilege-filtered
# view. This is an extra safeguard, not proof that the target is disposable.
object_count="$(python3 "$script_dir/postgres_cli.py" RESTORE_DATABASE_URL psql -X -A -t -v ON_ERROR_STOP=1 -c "SELECT count(*) FROM (SELECT c.oid FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp_%' UNION ALL SELECT p.oid FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_temp_%') objects")"
if [[ "$object_count" != "0" ]]; then
  echo "Restore target contains database objects; refusing to proceed" >&2; exit 1
fi
python3 "$script_dir/postgres_cli.py" RESTORE_DATABASE_URL pg_restore --no-owner --no-acl --exit-on-error --single-transaction "$1"
python3 "$script_dir/postgres_cli.py" RESTORE_DATABASE_URL psql -X -v ON_ERROR_STOP=1 -c "SELECT count(*) AS restored_tables FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE';"
echo "Restore completed. Review table counts and application smoke tests before relying on backups."
