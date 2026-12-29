"""Retirement boundary: no production startup or desktop mapping registration.

Old cache/history data and migration files are deliberately not deleted here.
The separately tested shared Sales/stoplists credential path remains intact.
"""
import ast
from pathlib import Path


def test_retired_attendance_collector_and_admin_mapping_not_wired_in_app():
    src=Path("app.py").read_text()
    tree=ast.parse(src)
    names={node.id for node in ast.walk(tree) if isinstance(node,ast.Name)}
    assert "roster_warm_context" not in names
    assert "register_iiko_identity_review" not in names
    assert "admin-iiko-identity-review.js" not in src
    assert "admin-iiko-same-point-review.js" not in src
    # Other application lifecycle and stoplist registration remain present.
    assert "schedule_notification_startup" in names
    assert "iiko_sales_worker" in names
    assert "stoplists_draft" in src


def test_retired_desktop_assets_removed_but_stoplist_admin_present():
    frontend=Path("frontend")
    for name in ("admin-iiko-identity-review.js","admin-iiko-same-point-review.js"):
        assert not (frontend/name).exists()
        assert name not in (frontend/"admin.html").read_text()
    assert "iikoIdentityReview" not in (frontend/"admin.js").read_text()
    assert "admin-stoplists-draft.js" in (frontend/"admin.html").read_text()
    assert "stoplistsDraft" in (frontend/"admin.js").read_text()
