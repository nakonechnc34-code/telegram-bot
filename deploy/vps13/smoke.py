"""Run inside the isolated ingress namespace. No external resolution or redirects."""
import concurrent.futures
from http.cookies import SimpleCookie
import json
from pathlib import Path
import sys
from urllib.parse import urlencode

from health import https

HOST = "wokkeruser.ru"
ORIGIN = "https://" + HOST
JAR = Path("/tmp/synthetic-cookie")
SESSION = "__Host-wokker_portal"
OVERVIEW = "/api/portal/sales/overview"


def send(jar, path, body=None, *, status=200, origin=ORIGIN, desktop=False, extra_headers=None):
    headers = {"Host": HOST, "Cookie": "; ".join(k+"="+v for k,v in jar.items())}
    if desktop:
        headers["X-Wokker-Portal"] = "sales"
    if body is not None:
        form = path == "/api/portal/launch"
        headers.update({"Origin": origin, "Sec-Fetch-Site": "same-origin",
                        "Content-Type": "application/x-www-form-urlencoded" if form else "application/json"})
        body = (urlencode(body) if form else json.dumps(body)).encode()
    headers.update(extra_headers or {})
    c = https()
    c.timeout = 12
    try:
        c.request("GET" if body is None else "POST", path, body=body, headers=headers)
        r = c.getresponse()
        data = r.read()
        if r.status != status:
            raise RuntimeError((path, r.status, status))
        for name, value in r.getheaders():
            if name.lower() == "set-cookie":
                cookies = SimpleCookie(value)
                for k, item in cookies.items():
                    if k == SESSION:
                        assert item["secure"] and item["httponly"] and item["samesite"]
                    jar[k] = item.value
        if status == 303:
            return r.headers["Location"]
        if path.startswith("/api/") and status != 404:
            return json.loads(data)
        return data
    finally:
        c.close()


def login():
    jar = {}
    send(jar, "/api/portal/session", status=401)
    assert b"portal-pilot" in send(jar, "/")
    send(jar, "/api/portal/login", {"login":"lab01", "password":sys.stdin.read().strip()})
    assert jar[SESSION]
    assert send(jar, "/api/portal/launch", {"destination":"/sales"}, status=303) == "/sales"
    assert send(jar, "/sales", status=303) == "/sales/workspace"
    assert b'wokker-portal" content="sales' in send(jar, "/sales/workspace")
    assert send(jar, "/api/portal/launch", {"destination":"/sales/mobile"}, status=303) == "/sales/mobile"
    assert b"app.js" in send(jar, "/sales/mobile")
    send(jar, OVERVIEW, {}, status=401, origin="https://other.invalid")
    send(jar, OVERVIEW, {"restaurant_key":"closed"}, status=403)
    send(jar, "/api/sales/login", {}, status=404)
    # A legitimate portal session never authorizes the legacy bearer path.
    for path in ("/api/sales/me", "/api/sales/restaurants", "/api/sales/dashboard"):
        send(jar, path, {}, status=403)
        send(jar, path, {}, status=403, desktop=True,
             extra_headers={"Authorization": "Bearer " + "x" * 43})
        send(jar, path, {}, status=403, desktop=True,
             extra_headers={"x-wokker-portal": "sales"})
        send(jar, path, {}, status=403, extra_headers={"X-Wokker-Portal": "other"})
        send({}, path, {}, status=401, desktop=True)
    send(jar, OVERVIEW, {}, status=403, extra_headers={"Authorization": "Bearer " + "x" * 43})
    send(jar, OVERVIEW, {}, status=404, extra_headers={"Host": "other.invalid"})
    send(jar, OVERVIEW, {}, status=404, extra_headers={"Forwarded": "host=" + HOST})
    send(jar, OVERVIEW, {}, status=404, extra_headers={"X-Forwarded-Host": HOST})
    send(jar, "/api/portal/sales/%6fverview", {}, status=404)
    assert send(jar, "/api/sales/me", {}, desktop=True)["success"]
    JAR.write_text(json.dumps(jar))


def read(jar, down=False):
    assert send(jar, "/api/portal/session")["ok"]
    assert send(jar, "/api/portal/workspace")["connected_modules"]["sales"] == "/sales"
    assert len(send(jar, "/api/portal/sales/restaurants")["restaurants"]) == 18
    code = 503 if down else 200
    view = send(jar, OVERVIEW, {"period":"1d","mobile_summary":True,"restaurant_keys":["f01"]}, status=code)
    full = send(jar, "/api/sales/dashboard", {"period":"1d","live_turnover":"include"}, desktop=True, status=code)
    if down:
        assert set(view) == set(full) == {"error"}
    else:
        assert view["live_today"]["turnover"] == 123.40
        assert len(full["data"]["by_restaurant"]) == 18


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "login":
        login()
    jar = json.loads(JAR.read_text())
    if mode == "burst":
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            calls = [pool.submit(send, dict(jar), OVERVIEW, {"mobile_summary":True}) for _ in range(20)]
            assert all(len(call.result()["restaurants"]) == 18 for call in calls)
    elif mode == "logout":
        old = dict(jar)
        send(jar, "/api/portal/logout", {})
        send(old, OVERVIEW, {}, status=401)
        send(old, "/api/sales/me", {}, status=401, desktop=True)
        JAR.unlink()
    else:
        read(jar, mode == "down")
    print("HTTPS_OK", mode)
