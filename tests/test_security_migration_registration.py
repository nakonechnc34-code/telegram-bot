"""Keep security migrations registered when reconciling release branches."""
import ast
from pathlib import Path


def _startup_migrations(root):
    module = ast.parse((root / "app.py").read_text(encoding="utf-8"))
    migrate = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "run_migrations"
    )
    paths = []
    for node in ast.walk(migrate):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "execute" or not node.args:
            continue
        read = node.args[0]
        if not isinstance(read, ast.Call) or not isinstance(read.func, ast.Attribute):
            continue
        path = read.func.value
        if (
            read.func.attr == "read_text"
            and isinstance(path, ast.BinOp)
            and isinstance(path.op, ast.Div)
            and isinstance(path.left, ast.Name)
            and path.left.id == "migrations"
            and isinstance(path.right, ast.Constant)
            and isinstance(path.right.value, str)
            and path.right.value.endswith(".sql")
        ):
            paths.append((node.lineno, node.col_offset, path.right.value))
    return [name for _, _, name in sorted(paths)]


def test_security_migrations_are_registered_once_in_dependency_order():
    root = Path(__file__).resolve().parents[1]
    expected = [
        "026_web_session_hash.sql",
        "027_login_rate_limits.sql",
        "028_login_rate_limit_pair.sql",
        "029_protected_upload_owners.sql",
        "030_legacy_upload_grants.sql",
        "031_legacy_upload_audit.sql",
        "033_medical_documents.sql",
        "034_medical_document_versions.sql",
        "035_medical_encryption.sql",
        "036_medical_scan_audit.sql",
        "037_security_incidents.sql",
        "038_security_response_targets.sql",
        "003_content_schema_compat.sql",
        "032_legacy_grant_invalidation.sql",
    ]
    registered = _startup_migrations(root)
    assert all((root / "database" / name).is_file() for name in expected)
    assert [name for name in registered if name in expected] == expected
