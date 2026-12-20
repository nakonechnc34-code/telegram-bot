"""Shared Apple subscription validation for enrollment and delivery."""
import base64
import re
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec


_ALPHABET = re.compile(r"[A-Za-z0-9_-]+")


def validate_key(value, size):
    if (not isinstance(value, str) or len(value) != (size * 8 + 5) // 6
            or not _ALPHABET.fullmatch(value)):
        raise ValueError("invalid key")
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if len(raw) != size or base64.urlsafe_b64encode(raw).decode().rstrip("=") != value:
        raise ValueError("invalid key")
    return raw


def validate_point(value):
    raw = validate_key(value, 65)
    if raw[0] != 4:
        raise ValueError("invalid public point")
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)


def valid_endpoint(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return False
    if any(not 33 <= ord(c) <= 126 for c in value) or any(c in value for c in "\\#?"):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return bool(
        parts.scheme == "https"
        and re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)*push\.apple\.com", parts.netloc)
        and parts.path and parts.path != "/" and not parts.path.startswith("//")
    )
