"""Default-off credential provider for a dedicated Wokker FCM sender."""
import base64
import json
import os
import re

_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_TOKEN_URI = "https://oauth2.googleapis.com/token"
_ENABLE = "WOKKER_FCM_DIRECT_KEY_ENABLED"
_SECRET = "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON"
_SECRET_B64 = "WOKKER_FCM_DIRECT_SERVICE_ACCOUNT_JSON_B64"
_MAX_JSON = 16384
_MAX_B64 = 4 * ((_MAX_JSON + 2) // 3)
_WOKKER_PROJECT = "wokker-62b62"
_WOKKER_SENDER = f"wokker-pilot-push@{_WOKKER_PROJECT}.iam.gserviceaccount.com"


class DirectCredentialUnavailable(RuntimeError):
    """Fixed diagnostic. Never propagate secret or provider details."""


def _read_secret(env):
    raw = env.get(_SECRET)
    encoded = env.get(_SECRET_B64)
    if encoded is None:
        return raw
    if (raw is not None or not isinstance(encoded, str)
            or not 1 <= len(encoded) <= _MAX_B64 or not encoded.isascii()):
        raise DirectCredentialUnavailable("direct_fcm_credential_unavailable")
    try:
        decoded = base64.b64decode(encoded, validate=True)
        if not 1 <= len(decoded) <= _MAX_JSON or base64.b64encode(decoded).decode("ascii") != encoded:
            raise ValueError
        return decoded.decode("utf-8")
    except ValueError:
        raise DirectCredentialUnavailable("direct_fcm_credential_unavailable") from None


def _safe_info(raw, project, email):
    if (not isinstance(project, str) or not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project)
            or not isinstance(email, str)
            or not (re.fullmatch(r"wokker-push-[a-z0-9-]{1,18}@" + re.escape(project)
                                 + r"\.iam\.gserviceaccount\.com", email)
                    or (project == _WOKKER_PROJECT and email == _WOKKER_SENDER))
            or not isinstance(raw, str) or not 1 <= len(raw) <= _MAX_JSON):
        raise DirectCredentialUnavailable("direct_fcm_credential_unavailable")
    try:
        info = json.loads(raw)
    except (ValueError, RecursionError):
        raise DirectCredentialUnavailable("direct_fcm_credential_unavailable") from None
    if (not isinstance(info, dict) or info.get("type") != "service_account"
            or info.get("project_id") != project or info.get("client_email") != email
            or info.get("token_uri") != _TOKEN_URI
            or info.get("universe_domain", "googleapis.com") != "googleapis.com"
            or not isinstance(info.get("private_key_id"), str)
            or not re.fullmatch(r"[a-f0-9]{40}", info["private_key_id"])
            or not isinstance(info.get("private_key"), str)
            or not info["private_key"].startswith("-----BEGIN PRIVATE KEY-----\n")
            or not info["private_key"].rstrip().endswith("-----END PRIVATE KEY-----")):
        raise DirectCredentialUnavailable("direct_fcm_credential_unavailable")
    # Discard endpoint and universe fields instead of passing arbitrary JSON across the SDK boundary.
    return {"token_uri": _TOKEN_URI, "client_email": email, "private_key": info["private_key"],
            "private_key_id": info["private_key_id"], "project_id": project}


def _refresh_google(info):
    from google.auth.transport.requests import Request
    from google.oauth2.service_account import Credentials
    from requests import Session

    credential = Credentials.from_service_account_info(info, scopes=[_SCOPE])
    with Session() as session:
        session.trust_env = False  # No environment-driven proxy, authentication or CA override.
        request = Request(session=session)

        def bounded_request(url, method="GET", body=None, headers=None, **kwargs):
            if url != _TOKEN_URI or method != "POST":
                raise DirectCredentialUnavailable("direct_fcm_credential_unavailable")
            response = request(url=url, method=method, body=body, headers=headers,
                               timeout=(4, 8), allow_redirects=False)
            if 300 <= response.status < 400:
                raise DirectCredentialUnavailable("direct_fcm_credential_unavailable")
            return response

        credential.refresh(bounded_request)
        return credential.token if credential.valid else None


def fresh_direct_fcm_token(project, expected_email, *, env=None, refresh=None):
    """Explicit direct-key lane, no ADC fallback and no activity unless called after preflight."""
    env = os.environ if env is None else env
    if env.get(_ENABLE) != "1":
        raise DirectCredentialUnavailable("direct_fcm_credential_disabled")
    info = _safe_info(_read_secret(env), project, expected_email)
    try:
        token = (_refresh_google if refresh is None else refresh)(info)
    except Exception:
        raise DirectCredentialUnavailable("direct_fcm_credential_unavailable") from None
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_.\-]{20,4096}", token):
        raise DirectCredentialUnavailable("direct_fcm_credential_unavailable")
    return token
