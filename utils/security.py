# utils/security.py
import time
import json
import hashlib
import secrets
import threading
import nh3
import tinycss2
import re
from config import LOGIN_RE


# ============= ПАРОЛИ =============
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt, hash_hex = stored.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
        return secrets.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


# ============= ВАЛИДАЦИЯ ЛОГИНА =============
def validate_login_data(body):
    if not isinstance(body, dict):
        return None, "invalid_json"
    login = body.get("login")
    password = body.get("password")
    if not isinstance(login, str) or not isinstance(password, str):
        return None, "invalid_data"
    login = login.strip().lower()
    if not LOGIN_RE.match(login):
        return None, "invalid_login_format"
    if not password:
        return None, "password_required"
    return {"login": login, "password": password}, None


# ============= RATE LIMITING =============
_login_attempts = {}
_login_lock = threading.Lock()


def _check_rate_limit(ip):
    now = time.time()
    with _login_lock:
        if ip not in _login_attempts:
            _login_attempts[ip] = []
        _login_attempts[ip] = [t for t in _login_attempts[ip] if now - t < 60]
        if len(_login_attempts[ip]) >= 5:
            return False
        _login_attempts[ip].append(now)
        return True


def _reset_rate_limit(ip):
    with _login_lock:
        _login_attempts.pop(ip, None)


# ============= XSS ЗАЩИТА =============
ALLOWED_TAGS = [
    'p', 'br', 'strong', 'b', 'i', 'em', 'u', 'ul', 'ol', 'li',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'table', 'thead', 'tbody', 'tr', 'th', 'td',
    'blockquote', 'a', 'span', 'div', 'img',
]
ALLOWED_ATTRS = {
    'a': ['href', 'target', 'rel'],
    'td': ['colspan', 'rowspan'],
    'th': ['colspan', 'rowspan'],
    'img': ['src', 'alt', 'width', 'height'],
    '*': ['class'],
}
ALLOWED_PROTOCOLS = ['http', 'https', 'mailto', 'tel']


# nh3 wraps the maintained Ammonia HTML parser/sanitizer. Fail closed: no
# fallback to an unsanitized body or to the retired Bleach implementation.
def _html_attributes(standard=False):
    attrs = {tag: set(names) for tag, names in ALLOWED_ATTRS.items()}
    if standard:
        attrs["*"].add("style")
        attrs["font"] = {"color"}
    return attrs


_STANDARDS_CSS = frozenset({
    'color', 'background-color', 'font-size', 'font-weight', 'font-style',
    'font-family', 'text-align', 'text-decoration', 'line-height',
    'white-space', 'margin', 'margin-top', 'margin-bottom',
    'padding', 'padding-left', 'text-indent',
})
_SAFE_CSS_FUNCTIONS = frozenset({"rgb", "rgba", "hsl", "hsla", "calc", "min", "max", "clamp"})
_SAFE_CSS_TOKENS = frozenset({
    "ident", "number", "dimension", "percentage", "hash", "string",
    "whitespace", "literal", "comment",
})
_SAFE_FONT_COLOR = re.compile(r'^(?:#[0-9a-fA-F]{3,8}|[a-zA-Z]{1,24}|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\))$')


def _safe_css_tokens(tokens, depth=0):
    # Reject URLs, parse errors, arbitrary functions (including escaped names),
    # and nested block tokens. Bounded recursion also rejects pathological input.
    if depth > 16:
        return False
    return all(
        token.type in _SAFE_CSS_TOKENS
        or (token.type == "function" and token.lower_name in _SAFE_CSS_FUNCTIONS
            and _safe_css_tokens(token.arguments, depth + 1))
        for token in tokens
    )


def _sanitize_standard_style(style):
    if len(style) > 16384:
        return ""
    kept = []
    for token in tinycss2.parse_declaration_list(style):
        if token.type == "declaration":
            if token.lower_name in _STANDARDS_CSS and _safe_css_tokens(token.value):
                kept.append(token)
        elif token.type in ("comment", "whitespace") and kept and kept[-1].type != token.type:
            kept.append(token)
    return tinycss2.serialize(kept).strip()


def _standard_attribute_filter(tag, name, value):
    if name == "style":
        return _sanitize_standard_style(value)
    if tag == 'font' and name == 'color':
        return value if _SAFE_FONT_COLOR.fullmatch(value.strip()) else None
    return value


# Construct each call's cleaner: no shared mutable parser state across threads.
# Explicit allowlists replace all library defaults; retained inert script text,
# explicit rel/target and relative URLs preserve the existing content contract.
def _sanitize_html(html_str, standard):
    if not html_str:
        return ""
    return nh3.clean(
        html_str,
        tags=set(ALLOWED_TAGS) | ({"font"} if standard else set()),
        attributes=_html_attributes(standard),
        url_schemes=set(ALLOWED_PROTOCOLS),
        clean_content_tags=set(),
        link_rel=None,
        attribute_filter=_standard_attribute_filter if standard else None,
    )


def sanitize_html(html_str):
    """Очищает HTML от XSS по явному белому списку."""
    return _sanitize_html(html_str, standard=False)


def sanitize_standard_html(html_str):
    """Сохраняет разрешённое оформление стандартов без HTML/CSS-кода."""
    return _sanitize_html(html_str, standard=True)


# ============= JSON СЕРИАЛИЗАТОР =============
from datetime import datetime, date
from decimal import Decimal


def _json_default(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _json_dumps(data):
    return json.dumps(data, ensure_ascii=False, default=_json_default)
