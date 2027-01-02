from pathlib import Path
from utils.upload_paths import upload_file


def test_regular_uploads_only(tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    original = root / "Урок 1 (копия).pdf"
    original.write_bytes(b"fixture")
    assert Path(upload_file(root, original.name)) == original
    (root / "shortcut").symlink_to(original)
    (root / "folder").mkdir()
    for name in ("", None, ".", "..", "folder", "shortcut", "missing", "folder/" + original.name, str(original)):
        assert upload_file(root, name) is None
