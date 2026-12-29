"""Static smoke checks for Soft Depth assets (no production DB required)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "frontend"

def test_soft_depth_assets_are_wired():
    html = (ROOT / "admin.html").read_text(encoding="utf-8")
    assert 'href="/admin-soft-depth.css?v=admin-stoplists-storage-20261229"' in html
    assert 'src="/admin-dashboard-soft-depth.js?v=admin-desktop-20261215"' in html
    main_script = html.index('src="/admin.js?v=admin-retired-attendance-20261229"')
    assert html.index('src="/admin-stoplists-draft.js?v=4"') < main_script
    assert "admin-iiko-identity-review.js" not in html
    assert "admin-iiko-same-point-review.js" not in html
    assert main_script < html.index('src="/admin-dashboard-soft-depth.js?v=admin-desktop-20261215"')

def test_dashboard_preserves_existing_endpoint_and_router():
    js = (ROOT / "admin-dashboard-soft-depth.js").read_text(encoding="utf-8")
    assert "PAGE_LOADERS.dashboard = loadSoftDepthDashboard" in js
    assert "/api/admin/dashboard/summary" in js
    for metric in ("stat-active", "stat-pending", "stat-medbooks", "stat-questions"):
        assert metric in js
    assert "esc(title)" in js and "esc(detail)" in js

def test_design_supports_mobile_and_accessible_focus():
    css = (ROOT / "admin-soft-depth.css").read_text(encoding="utf-8")
    assert "@media (max-width: 720px)" in css
    assert ":focus-visible" in css
    assert "prefers-reduced-motion" in css