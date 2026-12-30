#!/usr/bin/env bash
# Exact-source staging in disposable CI only; no application or user files copied.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "$#" = 1
stage=$1
test -d "$stage"
test -z "$(ls -A "$stage")"
kernel=d08cdd764af097badd9908e3006499d9527893ca
sales=0e46cbd89fb7f6fc318a195bdc56a3633e246589
collector=e919b11975d5d0a14e2d9f26c08bc4ac566765cb
for pair in "kernel:$kernel" "sales:$sales" "collector:$collector"; do
  name=${pair%%:*}; sha=${pair#*:}
  test "$(git -C "_pinned/$name" rev-parse HEAD)" = "$sha"
  test -z "$(git -C "_pinned/$name" status --porcelain --untracked-files=no)"
done
mkdir -p "$stage/utils" "$stage/scripts" "$stage/sql"
copy_exact() {
  local repo=$1 sha=$2 file=$3 dest=$4
  git -C "_pinned/$repo" show "$sha:$file" > "$stage/$dest"
}
copy_exact kernel "$kernel" utils/modular_iiko_kernel.py utils/modular_iiko_kernel.py
copy_exact kernel "$kernel" tests/fixtures/modular_iiko_kernel_pg17.sql sql/10-kernel.sql
copy_exact sales "$sales" utils/modular_sales_kernel.py utils/modular_sales_kernel.py
for file in modular_iiko_collector iiko_sales iiko_shared_admission iiko_shared_admission_core iiko_roster_sync_budget iiko_supabase_ca dedicated_direct_pg; do
  copy_exact collector "$collector" "utils/$file.py" "utils/$file.py"
done
for file in check_iiko_sales_access modular_iiko_collector; do
  copy_exact collector "$collector" "scripts/$file.py" "scripts/$file.py"
done
copy_exact collector "$collector" tests/fixtures/modular_iiko_collector_gate_pg17.sql sql/20-gate.sql
cmp "$stage/utils/modular_iiko_kernel.py" <(git -C _pinned/collector show "$collector:utils/modular_iiko_kernel.py")
fixture=tests/modular_iiko_sales_compose
for file in Dockerfile fixture_common.py collector_fixture.py sales_fixture.py portal_fixture.py smoke_client.py; do
  cp "$fixture/$file" "$stage/$file"
done
cp "$fixture/seed.sql" "$stage/sql/30-seed.sql"
chmod -R a+rX "$stage"
printf 'PINNED_KERNEL=%s\nPINNED_SALES=%s\nPINNED_COLLECTOR=%s\n' "$kernel" "$sales" "$collector"
