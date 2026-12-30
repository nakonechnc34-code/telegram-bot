#!/usr/bin/env bash
set -euo pipefail
# Exact external candidates, no merge or overlay on the working application.
dest=tests/sales_portal_lab/pinned
mkdir -p "$dest/utils"
kernel=d08cdd764af097badd9908e3006499d9527893ca
consumer=0e46cbd89fb7f6fc318a195bdc56a3633e246589
git -C "${KERNEL_SOURCE:-.}" show "$kernel:utils/modular_iiko_kernel.py" > "$dest/utils/modular_iiko_kernel.py"
git -C "${KERNEL_SOURCE:-.}" show "$kernel:tests/fixtures/modular_iiko_kernel_pg17.sql" > "$dest/kernel.sql"
git -C "${SALES_SOURCE:-.}" show "$consumer:utils/modular_sales_kernel.py" > "$dest/utils/modular_sales_kernel.py"
git -C "${HISTORY_SOURCE:-.}" show '6aae4d8df8b695dc71fb1456bbf0d9aaa06367a5:tests/labs/sales_history_fence/fence-fixture.sql' > "$dest/history-fence.sql"
mkdir -p "$dest/database" "$dest/frontend"
cp database/{002_create_sales_tables,004_sales_order_type_settings,036_sales_iiko_pilot,040_sales_iiko_unknown_metrics}.sql "$dest/database"
cp frontend/{sales.html,sales.js,sales.css,sales-v47.css,sales-mobile*,portal-sales.html} "$dest/frontend"
touch "$dest/utils/__init__.py"
cp tests/sales_portal_lab/{seed,probe}.py "$dest/"
chmod -R a+rX "$dest"
