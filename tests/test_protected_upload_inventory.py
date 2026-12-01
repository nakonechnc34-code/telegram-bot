from scripts.inventory_protected_uploads import collect_inventory, reference_name

import pytest


@pytest.mark.parametrize("value", [
    "https://example.test/uploads/document.pdf", "/uploads/../document.pdf",
    "/uploads/document.pdf?token=fixture", "/uploads/document.pdf#fragment",
    "/uploads/nested/document.pdf", "/uploads/private.env", "/uploads/.",
    "/uploads/bad\\name.pdf", "/uploads/bad\nname.pdf", None,
])
def test_reject_ambiguous_references(value):
    assert reference_name(value) is None


@pytest.mark.parametrize("prefix", ["/uploads/", "/api/download/"])
def test_accept_exact_supported_reference(prefix):
    assert reference_name(prefix + "document.pdf") == "document.pdf"


def test_inventory_does_not_read_or_modify_files(tmp_path):
    for name in ("registered.png", "legacy.pdf", "unreferenced.pdf", "deleted.pdf"):
        (tmp_path / name).write_bytes(b"fixture")
    (tmp_path / "unsafe.pdf").symlink_to(tmp_path / "legacy.pdf")
    refs = {
        "legacy.pdf": [{"kind": "standard", "id": 1, "status": "published"}],
        "missing.pdf": [{"kind": "news", "id": 2, "status": "published"}],
    }
    approvals = {"legacy.pdf": [{"kind": "standard", "id": 1, "approver_present": True}]}
    report = collect_inventory(tmp_path, {"registered.png": 1, "deleted.pdf": None}, refs, approvals)
    by_name = {row["filename"]: row for row in report["files"]}
    assert by_name["registered.png"]["status"] == "registered"
    assert by_name["deleted.pdf"]["status"] == "deleted_owner"
    assert by_name["legacy.pdf"]["status"] == "legacy_review_required"
    assert by_name["legacy.pdf"]["existing_grants"] == approvals["legacy.pdf"]
    assert by_name["unreferenced.pdf"]["status"] == "unreferenced_review_required"
    assert by_name["unsafe.pdf"]["status"] == "unsafe_entry"
    assert by_name["missing.pdf"]["status"] == "missing_file"
    assert (tmp_path / "legacy.pdf").read_bytes() == b"fixture"
    assert (tmp_path / "unsafe.pdf").is_symlink()
