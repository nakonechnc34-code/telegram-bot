import json
import pytest
from utils.wokker_fcm_transport import build_release_sender


def test_http_v1_constructs_only_a_short_lived_data_hint():
    class FakeResponse:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False
        def read(self, n):
            assert n == 4097
            return b'{}'
    calls = []
    sender = build_release_sender("wokker-test-proj", lambda: "synthetic_oauth_token_01",
        open_request=lambda req, **cfg: calls.append((req, cfg)) or FakeResponse())
    sender("test_registration_token:1234567890", {"kind": "android_release"})
    req, cfg = calls[0]
    assert cfg == {"timeout": 8}
    assert req.full_url == "https://fcm.googleapis.com/v1/projects/wokker-test-proj/messages:send"
    assert req.method == "POST"
    assert req.get_header("Authorization") == "Bearer synthetic_oauth_token_01"
    sent = json.loads(req.data)["message"]
    assert sent["data"] == {"kind": "android_release"} and "notification" not in sent
    assert sent["android"]["ttl"] == "120s"
    with pytest.raises(ValueError):
        sender("test_registration_token:1234567890", {"kind": "android_release", "url": "https://bad"})
    with pytest.raises(ValueError):
        build_release_sender("wokker-test-project/redirect", lambda: "synthetic_oauth_token_01")
    assert len(calls) == 1
