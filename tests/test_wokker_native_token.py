import hashlib
import hmac
from utils.wokker_native_token import TTL_SECONDS, from_authorization, issue, session_key

def test_android_token_namespace_and_expiration():
    t = 1797076800
    secret = bytes(32)
    token = issue(t)
    key = session_key(token, secret, t)
    assert key and len(key) == 64
    assert key != hmac.new(secret, b"wokker-web-portal-v1\x00" + token.encode(), hashlib.sha256).hexdigest()
    assert session_key(token, secret, t - 1) is None
    assert session_key(token, secret, t + TTL_SECONDS) is None
    assert session_key(token, secret, t + TTL_SECONDS - 1) == key
    assert issue(t) != token

def test_accepts_only_one_native_bearer():
    t = 1797076800
    token = issue(t)
    assert from_authorization(["Bearer " + token], bytes(32), t)
    for headers in ([], ["Basic " + token], ["Bearer " + token] * 2, ["Bearer m." + "a" * 43], ["Bearer " + "a" * 43]):
        assert from_authorization(headers, bytes(32), t) is None
