"""Regression contracts for deleting iiko imports safely."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_delete_import_requires_auth_and_checks_all_restaurants():
    source = (ROOT / "routes/sales.py").read_text(encoding="utf-8")
    route = source.split('async def delete_sales_import(', 1)[1].split('@routes.post("/api/sales/dashboard")', 1)[0]
    assert '@sales_required' in source.split('async def delete_sales_import(', 1)[0][-100:]
    assert 'allowed = await _sales_restaurant_scope(request)' in route
    assert 'keys.issubset(set(allowed))' in route
    assert 'SELECT DISTINCT restaurant_key FROM sales_records WHERE import_id=$1' in route
    assert 'async with conn.transaction():' in route


def test_delete_import_preserves_other_imports_and_refreshes_totals():
    source = (ROOT / "routes/sales.py").read_text(encoding="utf-8")
    route = source.split('async def delete_sales_import(', 1)[1].split('@routes.post("/api/sales/dashboard")', 1)[0]
    assert 'DELETE FROM sales_records WHERE import_id=$1' in route
    assert 'await _recalc_summary(conn, key)' in route
    assert 'DELETE FROM sales_imports WHERE id=$1' in route
    assert 'DELETE FROM sales_records WHERE restaurant_key=' not in route


def test_live_sales_does_not_expose_file_action_controls():
    source = (ROOT / "frontend/sales.js").read_text(encoding="utf-8")
    page = (ROOT / "frontend/sales.html").read_text(encoding="utf-8")
    assert 'sales-delete-import' not in source
    assert "'/api/sales/imports/delete'" not in source
    assert 'data-view="imports"' not in page
    assert 'id="upload-modal"' not in page
    assert "Экстренная синхронизация" in source


def test_sales_writes_share_bounded_transaction_lock():
    source = (ROOT / "routes/sales.py").read_text(encoding="utf-8")
    upload = source.split("async def upload_sales_file(", 1)[1].split("DEFAULT_ORDER_TYPES", 1)[0]
    delete = source.split("async def delete_sales_import(", 1)[1].split("@routes.post", 1)[0]
    for route in (upload, delete):
        assert route.index("SET LOCAL lock_timeout") < route.index("pg_advisory_xact_lock(814726, 1)")
        assert route.index("pg_advisory_xact_lock(814726, 1)") < route.index("FOR NO KEY UPDATE")
        assert "LockNotAvailableError, DeadlockDetectedError, QueryCanceledError" in route
        assert "status=409" in route
    assert 'SELECT status FROM sales_imports WHERE id=$1 FOR UPDATE' in upload
    assert upload.index("pg_advisory_xact_lock(814726, 1)") < upload.index("SELECT status FROM sales_imports") < upload.index("await _save_records")
    assert 'imp["status"] == "processing"' not in delete
    assert delete.index("pg_advisory_xact_lock(814726, 1)") < delete.index("FOR UPDATE")
    assert "contention=%s sqlstate=%s" in delete
