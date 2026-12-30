"""Guard against reaching the opt-in Bleach email-linkification path.

GHSA-g75f-g53v-794x is still reported by the dependency audit. These checks
restrict assessed application paths, not the library or arbitrary dependencies.
"""

import ast
from pathlib import Path

import bleach
import pytest
from bleach.linkifier import LinkifyFilter

from utils.security import sanitize_html, sanitize_standard_html


@pytest.mark.parametrize("sanitize", (sanitize_html, sanitize_standard_html))
def test_html_sanitizers_do_not_enter_email_linkification(monkeypatch, sanitize):
    def unexpected(*args, **kwargs):
        pytest.fail("email linkification is not an allowed HTML sanitizer operation")

    monkeypatch.setattr(bleach, "linkify", unexpected)
    monkeypatch.setattr(LinkifyFilter, "handle_email_addresses", unexpected)
    ordinary = "Contact example@example.org"
    result = sanitize(f'<p>{ordinary} <a href="mailto:help@example.org">Link</a></p>')
    assert ordinary in result
    assert result.count('<a ') == 1
    assert 'href="mailto:help@example.org"' in result
    text = "unlinked text " * 2500
    assert sanitize(f"<p>{text}</p>") == f"<p>{text}</p>"


def test_runtime_source_does_not_opt_in_to_bleach_linkification():
    root = Path(__file__).resolve().parents[1]
    paths = sorted(root.glob("*.py"))
    for folder in ("routes", "utils", "middleware", "services", "workers"):
        paths.extend(sorted((root / folder).rglob("*.py")))
    assert len(paths) > 20
    forbidden = {"linkify", "Linker", "LinkifyFilter", "parse_email", "handle_email_addresses"}
    hits = []
    for path in paths:
        parsed = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(parsed):
            violation = (
                isinstance(node, ast.Import)
                and any(alias.name.startswith("bleach.linkifier") for alias in node.names)
            ) or (
                isinstance(node, ast.ImportFrom)
                and ((node.module or "").startswith("bleach.linkifier")
                     or (node.module == "bleach" and any(alias.name in forbidden | {"linkifier"} for alias in node.names)))
            ) or (
                isinstance(node, ast.Attribute) and node.attr in forbidden | {"linkifier"}
            ) or (
                isinstance(node, ast.keyword) and node.arg == "parse_email"
            ) or (
                isinstance(node, ast.Call) and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
                and node.args[0].value.startswith("bleach.linkifier")
                and (getattr(node.func, "id", None) in ("__import__", "import_module")
                     or getattr(node.func, "attr", None) == "import_module")
            )
            if violation:
                hits.append(f"{path.relative_to(root)}:{node.lineno}")
    assert not hits, "Review email-linkifier reachability: " + ", ".join(hits)
