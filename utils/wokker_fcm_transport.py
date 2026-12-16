"""Optional HTTP-v1 adapter. No configured sender, worker, cron or import side effect."""
import json
import re
from urllib.request import build_opener, HTTPRedirectHandler, Request


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def build_release_sender(project, get_access_token, *, open_request=None):
    return _build_sender(project, get_access_token, "android_release", open_request=open_request)


def build_manual_work_pilot_sender(project, get_access_token, *, open_request=None):
    return _build_sender(project, get_access_token, "work_event", open_request=open_request)


def _build_sender(project, get_access_token, kind, *, open_request=None):
    """The owner-controlled caller supplies a short-lived FCM-scoped OAuth token."""
    if not isinstance(project, str) or not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
        raise ValueError("Invalid Firebase project identifier")
    address = f"https://fcm.googleapis.com/v1/projects/{project}/messages:send"
    call = open_request if open_request is not None else build_opener(_NoRedirect()).open

    def send(registration_token, data):
        if not isinstance(registration_token, str) or not re.fullmatch(r"[A-Za-z0-9_:.\-]{20,4096}", registration_token):
            raise ValueError("Invalid registration token")
        if data != {"kind": kind}:
            raise ValueError("Only the selected data-only hint is supported")
        access = get_access_token()
        if not isinstance(access, str) or not re.fullmatch(r"[A-Za-z0-9_.\-]{20,4096}", access):
            raise ValueError("Invalid sender credential")
        request = Request(address, json.dumps({"message": {
            "token": registration_token, "data": {"kind": kind},
            "android": {"priority": "high", "ttl": "120s"},
        }}, separators=(",", ":")).encode(), headers={
            "Authorization": "Bearer " + access, "Content-Type": "application/json",
            "Accept": "application/json",
        }, method="POST")
        try:
            with call(request, timeout=8) as response:
                if response.status != 200 or len(response.read(4097)) > 4096:
                    raise RuntimeError("FCM did not acknowledge the request")
        except Exception:
            # Do not log request/response, token, or sensitive sender diagnostics.
            raise RuntimeError("FCM delivery was not confirmed") from None
    return send
