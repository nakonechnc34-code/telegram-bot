"""Short-lived workload ADC only. Optional dependency; no import-time credential lookup."""
_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


class CredentialUnavailable(RuntimeError):
    pass


def fresh_adc_token():
    """Use workload credentials only; do not fall back to personal gcloud accounts or key files."""
    import os
    import google.auth
    from google.auth.compute_engine.credentials import Credentials as ComputeCredentials
    from google.auth.external_account import Credentials as ExternalCredentials
    from google.auth.transport.requests import Request

    # No executable credential helpers or personal OAuth. If external credentials
    # are explicitly supplied, inspect their type before asking ADC to load them.
    if os.getenv("GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES") not in (None, "", "0"):
        raise CredentialUnavailable("unsupported_credentials")
    path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if path:
        import json

        with open(path, "rb") as stream:
            source = stream.read(65537)
        if len(source) > 65536:
            raise CredentialUnavailable("unsupported_credentials")
        item = json.loads(source)
        if (not isinstance(item, dict) or item.get("type") != "external_account" or
                not isinstance(item.get("credential_source"), dict) or
                "executable" in item["credential_source"]):
            raise CredentialUnavailable("unsupported_credentials")
    credentials, _ = google.auth.default(scopes=[_SCOPE])
    if not isinstance(credentials, (ComputeCredentials, ExternalCredentials)):
        raise CredentialUnavailable("unsupported_credentials")
    request = Request()

    def bounded_request(*args, **kwargs):
        timeout = kwargs.get("timeout")
        kwargs["timeout"] = min(timeout, 8) if isinstance(timeout, (int, float)) else 8
        return request(*args, **kwargs)

    credentials.refresh(bounded_request)
    if not credentials.valid or not isinstance(credentials.token, str):
        raise CredentialUnavailable("credential_unavailable")
    return credentials.token

