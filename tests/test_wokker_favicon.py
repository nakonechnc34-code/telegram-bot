import re
import struct
from pathlib import Path

from utils.wokker_favicon import FAVICON_SOURCE, with_favicon_source


def test_favicon_is_the_only_added_source_on_strict_pages():
    strict = "default-src 'none'; script-src 'self'; frame-ancestors 'none';"
    with_data = strict + " img-src data:;"
    assert with_favicon_source(strict) == strict + f" img-src {FAVICON_SOURCE};"
    assert with_favicon_source(with_data) == strict + f" img-src data: {FAVICON_SOURCE};"
    accepted = strict + " img-src 'self' blob:;"
    assert with_favicon_source(accepted) == accepted
    assert with_favicon_source(with_favicon_source(with_data)) == with_favicon_source(with_data)


def test_user_facing_documents_share_a_single_tab_icon():
    directory = Path(__file__).resolve().parents[1] / "frontend"
    pages = list(directory.glob("*.html"))
    assert len(pages) >= 20
    for page in pages:
        tags = re.findall(r'<link\b(?=[^>]*\brel=["\']icon["\'])[^>]*>',
                          page.read_text(encoding="utf-8"), flags=re.I)
        assert len(tags) == 1, page.name
        assert 'href="/favicon.ico?v=wokker-winter-1"' in tags[0], page.name
    ico = (directory / "wokker-winter-favicon.ico").read_bytes()
    assert struct.unpack_from("<HHH", ico) == (0, 1, 3)
    assert [ico[6 + i * 16] for i in range(3)] == [16, 32, 48]
