"""Migration parity and fail-closed tests for the actual content sanitizers."""
import asyncio
import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from utils.security import sanitize_html, sanitize_standard_html


@pytest.mark.parametrize("sanitize,source,expected", [
    (sanitize_html, '<p class="note"><strong>Текст</strong><br><em>ещё</em></p>', '<p class="note"><strong>Текст</strong><br><em>ещё</em></p>'),
    (sanitize_html, '<a href="mailto:help@example.org" target="_blank" rel="nofollow">Email</a>', '<a href="mailto:help@example.org" target="_blank" rel="nofollow">Email</a>'),
    (sanitize_html, '<a href="/news">Новости</a><a href="tel:+74951234567">Call</a>', '<a href="/news">Новости</a><a href="tel:+74951234567">Call</a>'),
    (sanitize_html, '<img src="https://example.test/x.png" alt="Фото" width="100" height="80">', '<img src="https://example.test/x.png" alt="Фото" width="100" height="80">'),
    (sanitize_html, '<table><tr><td colspan="2">A</td></tr></table>', '<table><tbody><tr><td colspan="2">A</td></tr></tbody></table>'),
    (sanitize_html, '<ol><li>Первый</li><li>Второй</li></ol><blockquote>Фраза</blockquote>', '<ol><li>Первый</li><li>Второй</li></ol><blockquote>Фраза</blockquote>'),
    (sanitize_html, '<p style="color:red">Text</p>', '<p>Text</p>'),
    (sanitize_standard_html, '<h2 style="color: red; text-align: center; font-size: 20px">Правила</h2>', '<h2 style="color: red; text-align: center; font-size: 20px;">Правила</h2>'),
    (sanitize_standard_html, '<p style="margin-top:0;margin-bottom:0;padding-left:24px;text-indent:-24px">1.&nbsp;Шаг</p>', '<p style="margin-top:0;margin-bottom:0;padding-left:24px;text-indent:-24px;">1.&nbsp;Шаг</p>'),
    (sanitize_standard_html, '<font color="#c00000"><b>Важный заголовок</b></font>', '<font color="#c00000"><b>Важный заголовок</b></font>'),
    (sanitize_standard_html, '<p style="margin: 1px 2px; padding: 3px; white-space: pre-wrap; font-family: Times New Roman; color: rgb(20, 33, 45)">X</p>', '<p style="margin: 1px 2px; padding: 3px; white-space: pre-wrap; font-family: Times New Roman; color: rgb(20, 33, 45);">X</p>'),
    (sanitize_standard_html, '&lt;script&gt;alert(1)&lt;/script&gt;', '&lt;script&gt;alert(1)&lt;/script&gt;'),
])
def test_existing_content_parity(sanitize, source, expected):
    assert sanitize(source) == expected
    assert sanitize(expected) == expected


@pytest.mark.parametrize("sanitize", (sanitize_html, sanitize_standard_html))
@pytest.mark.parametrize("payload", [
    '<a href="java&#x09;script:alert(1)">A</a>',
    '<img src="data:image/svg+xml;base64,abc" onerror="alert(1)">',
    '<svg><a xlink:href="javascript:alert(1)">A</a></svg>',
    '<math><mtext><img src=x onerror=alert(1)></mtext></math>',
    '<iframe src="javascript:alert(1)"></iframe>',
    '<script>alert(1)</script><p onclick="alert(1)">X</p>',
])
def test_xss_and_disallowed_schemes(sanitize, payload):
    result = sanitize(payload).lower()
    for forbidden in ("<script", "<svg", "<math", "<iframe", "onerror=", "onclick=", "javascript:", "data:image", "xlink:"):
        assert forbidden not in result


@pytest.mark.parametrize("payload", [
    'background-color: url(https://evil.example/x);',
    r'background-color: u\72 l(https://evil.example/x);',
    'font-size: expression(1);',
    'font-family: var(--external);',
    'background-image: url(https://evil.example/x);',
    'position:fixed;',
    'color:rgb(url(https://evil.example/x));',
    'color:' + 'calc(' * 18 + '0' + ')' * 18 + ';',
])
def test_css_rejects_urls_unsupported_functions_and_depth(payload):
    result = sanitize_standard_html(f'<p style="{payload}font-weight:bold">Text</p>')
    assert result == '<p style="font-weight:bold;">Text</p>'


def test_long_text_remains_inert_and_explicit_mailto_remains():
    ordinary = "Contact example@example.org"
    text = "unlinked text " * 2500
    for sanitize in (sanitize_html, sanitize_standard_html):
        assert sanitize(f"<p>{text}</p>") == f"<p>{text}</p>"
        result = sanitize(f'<p>{ordinary} <a href="mailto:help@example.org">Link</a></p>')
        assert ordinary in result and result.count('<a ') == 1
        assert 'href="mailto:help@example.org"' in result


@pytest.mark.parametrize("handler,standard,payload", [
    ("handle_news_suggest", False, '<p style="color:red" onclick="alert(1)">Новость <a href="javascript:alert(1)">ссылка</a></p>'),
    ("handle_standards_suggest", False, '<p style="color:red" onclick="alert(1)">Стандарт</p>'),
    ("handle_admin_standard_add", True, '<p style="color: red; background-color:url(https://evil.example/x)" onclick="alert(1)">Стандарт</p>'),
    ("handle_admin_faq_save", False, '<b onclick="alert(1)">Ответ</b>'),
])
def test_content_handlers_pass_sanitized_body_to_database(monkeypatch, handler, standard, payload):
    from routes import content
    expected = (sanitize_standard_html if standard else sanitize_html)(payload)
    calls = []

    class Cursor:
        def execute(self, query, params=()):
            calls.append((query, params))
        def fetchone(self):
            return {"id": 1, "next_sort": 1}

    class Connection:
        @contextmanager
        def cursor(self, **kwargs):
            yield Cursor()

    @contextmanager
    def connect():
        yield Connection()

    async def run(fn, *args):
        return fn(*args)

    class Request:
        async def json(self):
            return {"title": "Title", "body": payload, "question": "Question", "answer": payload}

    monkeypatch.setattr(content, "get_auth_user", AsyncMock(return_value=({"user_id": 1}, None)))
    monkeypatch.setattr(content, "get_admin_user", AsyncMock(return_value=({"user_id": 1}, None)))
    monkeypatch.setattr(content, "require_perm", lambda *_: None)
    monkeypatch.setattr(content, "_is_tu", lambda _: False)
    monkeypatch.setattr(content, "operations_admin", lambda _: True)
    monkeypatch.setattr(content, "get_conn", connect)
    monkeypatch.setattr(content, "_run", run)
    response = asyncio.run(getattr(content, handler)(Request()))
    assert response.status == 200 and json.loads(response.body)["ok"]
    assert any(expected in params for _, params in calls)
    assert all(payload not in params for _, params in calls)


def test_dependency_manifest_retires_bleach():
    requirements = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text()
    assert "nh3==0.3.8" in requirements
    assert not any(line.strip().lower().startswith("bleach") for line in requirements.splitlines())
