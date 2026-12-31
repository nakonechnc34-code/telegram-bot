"""Inside the synthetic entry container. HTTPS only, secrets stay in memory."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import socket
import ssl
import sys

HOST = "wokkeruser.ru"
ORIGIN = "https://" + HOST
LOGIN = "/api/portal/login"
MOBILE = "/api/portal/mobile/login"
SESSION = "/api/portal/session"
LOGOUT = "/api/portal/logout"
ENTRY = "/api/portal/closed/sales-entry"
COOKIE = "__Host-wokker_portal"
TLS = ssl.create_default_context(cafile="/keys/tls.crt")


class Local(HTTPSConnection):
    def connect(self):
        with socket.socket(socket.AF_UNIX) as raw:
            raw.settimeout(self.timeout)
            raw.connect("/tmp/entry.sock")
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)


def call(path, expected, token=None, *, body=None, host=HOST, origin=ORIGIN, extra=()):
    conn = Local(HOST, context=TLS, timeout=12)
    try:
        read = path == SESSION
        conn.putrequest("GET" if read else "POST", path, skip_host=True)
        conn.putheader("Host", host)
        if token:
            conn.putheader("Cookie", COOKIE + "=" + token)
        if origin:
            conn.putheader("Origin", origin)
        for k, v in extra:
            conn.putheader(k, v)
        payload = None if read else json.dumps(body or {}).encode()
        if payload:
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(payload)))
        conn.endheaders(payload)
        response = conn.getresponse()
        data = response.read()
        if expected == (400, 404) and response.status in expected:  # duplicate Host may fail in HTTP parser
            return
        if response.status != expected:
            raise RuntimeError((path, response.status, expected))
        if path == ENTRY:
            assert not data and response.headers["Cache-Control"] == "no-store"
            assert not response.headers.get("Set-Cookie")
        if expected == 200 and path in (LOGIN, MOBILE, LOGOUT):
            jar = SimpleCookie()
            for header in response.headers.get_all("Set-Cookie"):
                jar.load(header)
            item = jar[COOKIE]
            assert item["secure"] and item["httponly"] and item["samesite"] == "Lax"
            assert item["path"] == "/" and not item["domain"]
            if path == LOGOUT:
                assert not item.value
            else:
                assert item.value and item.value.startswith("m.") == (path == MOBILE)
                return item.value
    finally:
        conn.close()


def login(password):
    for name, context in ((HOST, ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)), ("bad.invalid", TLS)):
        try:
            Local(name, context=context, timeout=4).connect()
        except ssl.SSLError:
            continue
        raise AssertionError("unexpected TLS acceptance")
    creds = {"login": "lab99", "password": password}
    call(LOGIN, 404, body=creds, host="bad.invalid")
    call(LOGIN, 403, body=creds, origin="https://bad.invalid")
    call(LOGIN, 401, body=dict(creds, password=password[::-1] + "!"))
    old = call(LOGIN, 200, body=creds)
    owner = call(LOGIN, 200, old, body=creds)
    assert owner != old
    call(ENTRY, 401, old)
    mobile = call(MOBILE, 200, body=creds)
    for login_name in ("lab98", "lab95"):
        denied = call(LOGIN, 200, body=dict(creds, login=login_name))
        call(ENTRY, 403, denied)
        if login_name == "lab98":
            call(LOGOUT, 200, denied)
    call(ENTRY, 401)
    call(ENTRY, 401, "x" * 43)
    call(ENTRY, 404, owner, host=HOST + ":443")
    call(ENTRY, (400, 404), owner, extra=[("Host", "bad.invalid")])
    call(ENTRY, 404, owner, host="bad.invalid")
    call(ENTRY, 403, owner, origin=None)
    call(ENTRY, 403, owner, origin="https://sub." + HOST)
    for header in ("Origin", "Authorization", "X-Forwarded-Host", "Forwarded", "X-Wokker-Portal", "X-Token"):
        call(ENTRY, 403, owner, extra=[(header, ORIGIN)])
    call(ENTRY, 401, owner, extra=[("Cookie", COOKIE + "=" + owner)])
    call(ENTRY, 401, owner + "; " + COOKIE + "=" + owner)
    call(ENTRY, 400, owner, body={"principal": 99, "restaurant_key": "own"})
    call(ENTRY + "?scope=all", 404, owner)
    for path in ("/api/sales/login", "/api/portal/sales/overview", "/day", "/fixture"):
        call(path, 404, owner)
    call(ENTRY, 204, owner)
    call(ENTRY, 204, mobile)
    print("LOGIN_OK HTTPS SNI Host Origin desktop mobile rotation scope bypass", flush=True)
    return owner, mobile, denied


def exercise():
    owner, mobile, other = login(sys.stdin.readline().strip())
    with ThreadPoolExecutor(max_workers=1) as pool:
        for line in sys.stdin:
            mode = line.strip()
            if mode in ("up", "down", "denied"):
                for cookie in (owner, mobile):
                    call(SESSION, 200, cookie)
                    call(ENTRY, {"up": 204, "down": 503, "denied": 403}[mode], cookie)
            elif mode == "expired":
                call(ENTRY, 401, other)
                call(ENTRY, 204, owner)
            elif mode == "start":
                pending = pool.submit(call, ENTRY, 401, owner)
            elif mode == "logout":
                call(LOGOUT, 200, owner)
                call(SESSION, 401, owner)
            elif mode == "revoked":
                pending.result(timeout=10)
                call(ENTRY, 401, owner)
            else:
                raise ValueError()
            print(mode.upper() + "_OK", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["health"]:
        call(SESSION, 401)
    elif sys.argv[1:] == ["check"] and __debug__:
        exercise()
    else:
        raise SystemExit("OFF")
