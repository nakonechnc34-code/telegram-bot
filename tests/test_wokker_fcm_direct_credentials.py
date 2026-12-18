import asyncio
import base64
from contextlib import contextmanager
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from utils.wokker_fcm_direct_credentials import DirectCredentialUnavailable, _refresh_google, fresh_direct_fcm_token
from utils.wokker_fcm_transport import build_manual_work_pilot_sender
from utils.wokker_fcm_work_sender import prepare_work_sender


PROJECT = "wokker-62b62"
EMAIL = f"wokker-push-sender@{PROJECT}.iam.gserviceaccount.com"
TOKEN = "fixture_" + "a" * 24
KEY_JSON = {
    "type": "service_account", "project_id": PROJECT, "client_email": EMAIL,
    "token_uri": "https://oauth2.googleapis.com/token", "private_key_id": "a" * 40,
    "private_key": "-----BEGIN PRIVATE KEY-----\nfixture-no-usable-key\n-----END PRIVATE KEY-----\n",
}


def env(obj=KEY_JSON):
    return {"WOKKER_FCM_DIRECT_KEY_ENABLED": "1", "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON": json.dumps(obj)}


class DirectFcmCredentialsTest(unittest.TestCase):
    def test_disabled_never_reads_key(self):
        class Disabled(dict):
            def get(self, key):
                self.seen.append(key)
                if key != "WOKKER_FCM_DIRECT_KEY_ENABLED":
                    raise AssertionError("secret read with direct lane disabled")
                return None

        disabled = Disabled()
        disabled.seen = []
        with self.assertRaisesRegex(DirectCredentialUnavailable, "direct_fcm_credential_disabled"):
            fresh_direct_fcm_token(PROJECT, EMAIL, env=disabled)
        self.assertEqual(disabled.seen, ["WOKKER_FCM_DIRECT_KEY_ENABLED"])

    def test_amvera_base64_preserves_google_json_through_real_sdk(self):
        from datetime import datetime, timedelta, timezone
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from google.oauth2.service_account import Credentials
        from requests import Session

        email = f"wokker-pilot-push@{PROJECT}.iam.gserviceaccount.com"
        # This freshly generated local test key is never transmitted or persisted.
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode("ascii")
        raw = json.dumps({**KEY_JSON, "client_email": email, "private_key": pem}, indent=2)
        settings = {"WOKKER_FCM_DIRECT_KEY_ENABLED": "1", "WOKKER_FCM_WORK_SENDER_ENABLED": "1",
                    "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64": base64.b64encode(raw.encode()).decode()}

        def refresh(credential, _transport):
            self.assertEqual(credential.service_account_email, email)
            self.assertEqual(credential.scopes, ["https://www.googleapis.com/auth/firebase.messaging"])
            self.assertTrue(credential.sign_bytes(b"synthetic-check"))
            credential.token = TOKEN
            credential.expiry = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(tzinfo=None)

        with patch.object(Credentials, "refresh", autospec=True, side_effect=refresh) as mocked:
            with patch.object(Session, "request", side_effect=AssertionError("unexpected network")) as network:
                self.assertTrue(callable(asyncio.run(prepare_work_sender(PROJECT, email, env=settings))))
                mocked.assert_called_once()
                network.assert_not_called()

    def test_bad_encoded_and_conflicting_secrets_fail_closed_before_refresh(self):
        key = "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64"
        raw = json.dumps(KEY_JSON)
        good = base64.b64encode(raw.encode()).decode("ascii")
        for extra in ({key: good, "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON": raw},
                      {key: good + "!secret"}, {key: good + "\n"}, {key: ""},
                      {key: base64.b64encode(b"\xff").decode()}, {key: "x" * 21849},
                      {key: base64.b64encode(b" " * 16385).decode()}):
            with self.assertRaisesRegex(DirectCredentialUnavailable, "^direct_fcm_credential_unavailable$"):
                fresh_direct_fcm_token(PROJECT, EMAIL,
                                       env={"WOKKER_FCM_DIRECT_KEY_ENABLED": "1", **extra},
                                       refresh=lambda _: self.fail("attempted refresh"))

    def test_pilot_name_exception_does_not_apply_to_other_projects(self):
        other = "other-project"
        email = f"wokker-pilot-push@{other}.iam.gserviceaccount.com"
        with self.assertRaisesRegex(DirectCredentialUnavailable, "^direct_fcm_credential_unavailable$"):
            fresh_direct_fcm_token(other, email,
                                   env=env({**KEY_JSON, "project_id": other, "client_email": email}),
                                   refresh=lambda _: self.fail("attempted refresh"))

    def test_wrong_project_account_key_type_uri_domain_and_key_are_blocked(self):
        for field, value in [("project_id", "other-cloud"), ("client_email", "owner@example.com"),
                             ("type", "authorized_user"), ("token_uri", "https://example.com/token"),
                             ("universe_domain", "different"), ("private_key", "invalid"),
                             ("private_key_id", "invalid")]:
            with self.subTest(field=field):
                with self.assertRaisesRegex(DirectCredentialUnavailable, "direct_fcm_credential_unavailable"):
                    fresh_direct_fcm_token(PROJECT, EMAIL, env=env({**KEY_JSON, field: value}),
                                           refresh=lambda _: self.fail("attempted refresh"))

    def test_non_dedicated_sender_is_blocked_even_if_matching(self):
        email = f"firebase-adminsdk-test@{PROJECT}.iam.gserviceaccount.com"
        with self.assertRaises(DirectCredentialUnavailable):
            fresh_direct_fcm_token(PROJECT, email, env=env({**KEY_JSON, "client_email": email}),
                                   refresh=lambda _: self.fail("attempted refresh"))

    def test_malformed_and_oversized_secret_do_not_leak(self):
        for item in ("not JSON with secret phrase", "x" * 16385, "null"):
            with self.assertRaisesRegex(DirectCredentialUnavailable, "^direct_fcm_credential_unavailable$"):
                fresh_direct_fcm_token(PROJECT, EMAIL, env={**env(), "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON": item},
                                       refresh=lambda _: self.fail("attempted refresh"))

    def test_safe_fields_only_and_work_transport_fixed_payload(self):
        seen = []

        def refresh(info):
            self.assertEqual(set(info), {"token_uri", "client_email", "private_key", "private_key_id", "project_id"})
            self.assertEqual(info["project_id"], PROJECT)
            return TOKEN

        @contextmanager
        def provider(req, timeout):
            seen.append((req, timeout))
            yield SimpleNamespace(status=200, read=lambda _: b"{}")

        sender = build_manual_work_pilot_sender(PROJECT, lambda: fresh_direct_fcm_token(
            PROJECT, EMAIL, env=env({**KEY_JSON, "extra_endpoint": "https://example.com"}), refresh=refresh),
            open_request=provider)
        sender("device_" + "1" * 24, {"kind": "work_event"})
        self.assertEqual(len(seen), 1)
        req, timeout = seen[0]
        self.assertEqual(req.full_url, f"https://fcm.googleapis.com/v1/projects/{PROJECT}/messages:send")
        self.assertEqual(req.get_header("Authorization"), "Bearer " + TOKEN)
        self.assertEqual(timeout, 8)
        self.assertEqual(json.loads(req.data)["message"]["data"], {"kind": "work_event"})

    def test_oauth_errors_and_invalid_tokens_are_redacted(self):
        def error(_):
            raise ValueError("provider response containing an injected secret")
        for refresh in (error, lambda _: None, lambda _: "invalid!"):
            with self.assertRaisesRegex(DirectCredentialUnavailable, "^direct_fcm_credential_unavailable$") as caught:
                fresh_direct_fcm_token(PROJECT, EMAIL, env=env(), refresh=refresh)
            self.assertTrue(caught.exception.__suppress_context__ or caught.exception.__context__ is None)

    def test_sdk_boundary_uses_only_firebase_scope_and_disables_proxies_and_redirects(self):
        from sys import modules
        request_calls = []
        seen = {}

        class FakeCredential:
            valid = True
            token = TOKEN
            def refresh(self, transport):
                with self_test.assertRaises(DirectCredentialUnavailable):
                    transport("https://example.test/unexpected", method="POST")
                with self_test.assertRaises(DirectCredentialUnavailable):
                    transport("https://oauth2.googleapis.com/token", method="POST")

        class FakeSession:
            def __enter__(self):
                seen["session"] = self
                return self
            def __exit__(self, *_):
                pass

        def info_factory(info, *, scopes):
            seen["info"] = info
            seen["scopes"] = scopes
            return FakeCredential()

        def request_factory(*, session):
            self.assertFalse(session.trust_env)
            def request(**kwargs):
                request_calls.append(kwargs)
                return SimpleNamespace(status=302)
            return request

        self_test = self
        with patch.dict(modules, {"google.auth.transport.requests": SimpleNamespace(Request=request_factory),
                                  "google.oauth2.service_account": SimpleNamespace(
                                      Credentials=SimpleNamespace(from_service_account_info=info_factory)),
                                  "requests": SimpleNamespace(Session=FakeSession)}):
            self.assertEqual(_refresh_google({"test": True}), TOKEN)
        self.assertEqual(seen["scopes"], ["https://www.googleapis.com/auth/firebase.messaging"])
        self.assertEqual(len(request_calls), 1)
        self.assertFalse(request_calls[0]["allow_redirects"])
        self.assertEqual(request_calls[0]["timeout"], (4, 8))
