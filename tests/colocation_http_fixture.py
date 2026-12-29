"""Synthetic co-location HTTP smoke; loopback fixture only."""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:18084"
LOGIN = {"login": "adm01", "password": "Synthetic-Colocation-Only!"}
POINT = {"key": "colocation_fixture_point", "name": "Synthetic co-location point"}


def request(path, body=None, token=None, expected=200):
    url = BASE + path
    if not path.startswith("/api/") and path != "/readyz":
        raise RuntimeError("fixture path refused")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    # No proxy inherited from CI, never follow redirects to other hosts.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=5) as response:
            status = response.status
            obj = json.load(response)
    except urllib.error.HTTPError as error:
        status = error.code
        obj = json.load(error)
    assert status == expected, "fixture route failed: " + path + " " + str(status)
    return obj


def main():
    if os.getenv("COLOCATION_TEST_ONLY") != "1" or len(sys.argv) != 2 or sys.argv[1] not in ("initial", "restart"):
        raise RuntimeError("disposable colocation fixture required")
    assert request("/readyz") == {"status": "ready"}
    login = request("/api/admin/login", LOGIN)
    assert login["ok"] and login["is_admin"]
    token = login["token"]
    assert request("/api/admin/me", {}, token)["profile"]["is_super_admin"] is True
    if sys.argv[1] == "initial":
        assert request("/api/admin/restaurant/add", POINT, token)["ok"]
    else:
        request("/api/admin/restaurant/add", POINT, token, expected=409)
    # Small repeated read workload, not a capacity benchmark.
    for _ in range(10):
        result = request("/api/admin/restaurants", {}, token)
        assert any(p["key"] == POINT["key"] for p in result["restaurants"])
    request("/api/auth/logout", {}, token)
    request("/api/admin/me", {}, token, expected=401)
    print("COLOCATION_HTTP_" + sys.argv[1].upper() + "_OK")


if __name__ == "__main__":
    main()
