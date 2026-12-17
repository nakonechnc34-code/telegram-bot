"""Общие утилиты Wokker. Чистые подмодули не должны загружать web config."""
from importlib import import_module as _import_module
from .common import safe_int, safe_float, generate_login_for

_SECURITY_EXPORTS = ("hash_password", "verify_password", "sanitize_html")
__all__ = ("safe_int", "safe_float", "generate_login_for", *_SECURITY_EXPORTS)


def __getattr__(name):
    if name not in _SECURITY_EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(_import_module(".security", __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()).union(__all__))
