"""Android Wokker pilot: a dedicated credential namespace, never a web cookie."""
import hashlib
import hmac
import re
import secrets

TTL_SECONDS = 12 * 60 * 60
_TOKEN = re.compile(r"wn1\.([0-9]{10})\.[A-Za-z0-9_-]{43}")

def issue(now: int) -> str:
    if not 1000000000 <= now <= 9999999999:
        raise ValueError("Invalid issuance time.")
    return "wn1." + str(now) + "." + secrets.token_urlsafe(32)

def session_key(token: str | None, secret: bytes | None, now: int) -> str | None:
    if token is None or secret is None or len(secret) != 32:
        return None
    match = _TOKEN.fullmatch(token)
    if not match or not 0 <= now-int(match[1]) < TTL_SECONDS:
        return None
    return hmac.new(secret, b"wokker-native-android-v1\x00"+token.encode("ascii"), hashlib.sha256).hexdigest()

def from_authorization(values: list[str], secret: bytes | None, now: int) -> str | None:
    if len(values) != 1 or not values[0].startswith("Bearer "):
        return None
    return session_key(values[0][7:], secret, now)
