from io import BytesIO

import pytest
from openpyxl import Workbook
from openpyxl.drawing.image import Image as SheetImage
from PIL import Image

from routes.control import sanitize_photo
from routes.control_operational_pdf import prepare_evidence
from routes.timesheet import _parse_excel_rows


def raster(fmt, **options):
    buf = BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format=fmt, **options)
    return buf.getvalue()


def test_pdf_does_not_open_tiff(monkeypatch):
    raw = raster("TIFF")
    Image.init()
    _, accept = Image.OPEN["TIFF"]

    def unexpected(*args, **kwargs):
        pytest.fail("TIFF decoder invoked")

    monkeypatch.setitem(Image.OPEN, "TIFF", (unexpected, accept))
    assert prepare_evidence({"photo": raw}) == {}


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_only_expected_photo_decoder(monkeypatch, fmt):
    raw = raster(fmt)
    original = Image.open

    def checked(fp, *args, **kwargs):
        assert tuple(kwargs.get("formats") or ()) == (fmt,)
        return original(fp, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Image, "open", checked)
        for thumb in (True, False):
            assert sanitize_photo(raw, thumbnail=thumb)[0]
    assert prepare_evidence({"photo": raw})["photo"].getSize() == (8, 8)


def test_animation_rejected():
    raw = raster("PNG", save_all=True, append_images=[Image.new("RGB", (8, 8))])
    with pytest.raises(ValueError):
        sanitize_photo(raw)
    assert prepare_evidence({"photo": raw}) == {}


def test_import_ignores_embedded_image(monkeypatch):
    wb = Workbook()
    ws = wb.active
    ws.append(["Табельный номер", "Подразделение", "20.11.2026"])
    ws.append(["021", "A", "09:00-12:00"])
    ws.append([None, None, "13:00-14:00"])
    ws.merge_cells("B2:B3")
    ws.add_image(SheetImage(BytesIO(raster("PNG"))), "D1")
    buf = BytesIO()
    wb.save(buf)
    monkeypatch.setattr(Image, "open", lambda *a, **kw: pytest.fail("embedded image opened"))
    assert _parse_excel_rows(buf.getvalue()) == [
        ("2026-11-20", "021", "09:00-12:00", "A"),
        ("2026-11-20", "021", "13:00-14:00", "A"),
    ]


@pytest.mark.parametrize("read_only", [True, False])
def test_chart_sheet_keeps_active_index_without_reading_drawings(monkeypatch, read_only):
    from openpyxl.chart import BarChart, Reference
    from utils.tabular_excel import load_tabular_workbook

    wb = Workbook()
    ws = wb.active
    ws.append([12])
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=1, min_row=1, max_row=1))
    wb.create_chartsheet("Chart", index=0).add_chart(chart)
    wb.active = ws
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    monkeypatch.setattr("openpyxl.reader.excel.find_images",
                        lambda *args: pytest.fail("drawing opened"))
    loaded = load_tabular_workbook(buf, read_only=read_only)
    try:
        assert loaded.active["A1"].value == 12
    finally:
        loaded.close()


def test_byte_limit_before_open(monkeypatch):
    raw = bytes(5 * 1024 * 1024 + 1)
    monkeypatch.setattr(Image, "open", lambda *a, **kw: pytest.fail("oversize input opened"))
    with pytest.raises(ValueError, match="invalid_photo_size"):
        sanitize_photo(raw)
    assert prepare_evidence({"photo": raw}) == {}


def test_pixel_limit_before_load(monkeypatch):
    raw = raster("PNG")
    original = Image.open

    def large_header(*args, **kwargs):
        im = original(*args, **kwargs)
        im._size = (5000, 4001)
        im.load = lambda: pytest.fail("oversize image decoded")
        return im

    monkeypatch.setattr(Image, "open", large_header)
    with pytest.raises(ValueError, match="invalid_photo"):
        sanitize_photo(raw)
    assert prepare_evidence({"photo": raw}) == {}


def test_sales_import_ignores_embedded_image(monkeypatch):
    from datetime import date
    from routes.sales import _parse_excel

    wb = Workbook()
    ws = wb.active
    ws.append(["sale_date", "total_amount", "quantity", "payment_method"])
    ws.append([date(2026, 12, 21), 125.5, 2, "Cash"])
    ws.add_image(SheetImage(BytesIO(raster("PNG"))), "F1")
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    monkeypatch.setattr(Image, "open", lambda *a, **kw: pytest.fail("embedded image opened"))
    monkeypatch.setattr("openpyxl.reader.excel.find_images",
                        lambda *args: pytest.fail("drawing opened"))
    records = _parse_excel(buf)
    assert len(records) == 1
    assert records[0]["sale_date"] == date(2026, 12, 21)
    assert records[0]["total_amount"] == 125.5
    assert records[0]["quantity"] == 2
    assert records[0]["payment_method"] == "Cash"


def test_signed_integer_tiff_rejected_before_decoder_and_arithmetic(monkeypatch):
    """Benign mode-I sample: reject unsupported decoder, don't exercise CVE's crash."""
    from PIL import ImageMath
    raw = BytesIO()
    Image.new("I", (8, 8), 7).save(raw, format="TIFF")
    Image.init()
    _, accept = Image.OPEN["TIFF"]

    def unexpected(*args, **kwargs):
        pytest.fail("signed-integer TIFF decoder or ImageMath invoked")

    monkeypatch.setitem(Image.OPEN, "TIFF", (unexpected, accept))
    for name in ("eval", "lambda_eval", "unsafe_eval"):
        if hasattr(ImageMath, name):
            monkeypatch.setattr(ImageMath, name, unexpected)
    with pytest.raises(ValueError):
        sanitize_photo(raw.getvalue())
    assert prepare_evidence({"photo": raw.getvalue()}) == {}


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_normal_upload_and_pdf_do_not_use_imagemath(monkeypatch, fmt):
    from PIL import ImageMath
    raw = raster(fmt)

    def unexpected(*args, **kwargs):
        pytest.fail("ImageMath is not an allowed operation on uploaded rasters")

    for name in ("eval", "lambda_eval", "unsafe_eval"):
        if hasattr(ImageMath, name):
            monkeypatch.setattr(ImageMath, name, unexpected)
    for thumb in (True, False):
        assert sanitize_photo(raw, thumbnail=thumb)[0]
    assert prepare_evidence({"photo": raw})["photo"].getSize() == (8, 8)


def test_runtime_modules_do_not_import_or_access_imagemath():
    """Defense-in-depth guard, not a proof about all transitive libraries.

    Catch ordinary imports, qualified attributes, and literal dynamic imports in
    the application's runtime source. Do not relax the package vulnerability
    audit until an actually patched stable version is available.
    """
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    paths = [root / "app.py"]
    for folder in ("routes", "utils", "middleware", "services", "workers"):
        paths.extend(sorted((root / folder).rglob("*.py")))
    assert len(paths) > 20  # Don't pass accidentally on an empty source tree.
    hits = []
    for path in paths:
        parsed = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(parsed):
            forbidden = (
                isinstance(node, ast.Import)
                and any(alias.name in ("PIL.ImageMath", "PIL._imagingmath") for alias in node.names)
            ) or (
                isinstance(node, ast.ImportFrom)
                and (node.module in ("PIL.ImageMath", "PIL._imagingmath")
                     or (node.module == "PIL"
                         and any(alias.name in ("ImageMath", "_imagingmath") for alias in node.names)))
            ) or (
                isinstance(node, ast.Attribute)
                and node.attr in ("ImageMath", "_imagingmath")
            ) or (
                isinstance(node, ast.Call)
                and isinstance(node.func, (ast.Name, ast.Attribute))
                and (getattr(node.func, "id", None) in ("__import__", "import_module")
                     or getattr(node.func, "attr", None) == "import_module")
                and node.args and isinstance(node.args[0], ast.Constant)
                and node.args[0].value in ("PIL.ImageMath", "PIL._imagingmath")
            )
            if forbidden:
                hits.append(f"{path.relative_to(root)}:{node.lineno}")
    assert not hits, "ImageMath is not an allowed application runtime dependency: " + ", ".join(hits)
