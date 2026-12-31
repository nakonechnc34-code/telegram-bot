"""Private HTTPS from the central portal UID; no fixture credentials in output."""
from concurrent.futures import ThreadPoolExecutor
from check import call, LOGIN, MOBILE, LOGOUT, SESSION
import sys

PREFIX = "/api/portal/closed/module-entry/"
MODULES = ("control", "tabell", "orders")

def test():
    password = sys.stdin.readline().strip()
    creds = {"login": "lab99", "password": password}
    owner = call(LOGIN, 200, body=creds)
    mobile = call(MOBILE, 200, body=creds)
    denied = [call(LOGIN, 200, body=dict(creds, login=login)) for login in ("lab98", "lab95")]
    def probe(module, expected, token=owner, **kw):
        return call(PREFIX + module, expected, token, **kw)
    for module in MODULES:
        probe(module, 204)
        probe(module, 204, mobile)
        probe(module, 401, None)
        for token in denied:
            probe(module, 403, token)
        probe(module, 400, body={"scope": "all"})
        probe(module, 403, extra=[("Authorization", "Bearer invalid")])
        probe(module, 403, origin=None)
    for path in (PREFIX+"invoices", "/api/portal/order-invoices/setup", "/api/portal/orders/submit",
                 "/api/timesheet/login", "/api/portal/timesheet/matrix", "/api/portal/control/report",
                 "/api/control/checks/photo"):
        call(path, 404, owner)
    print("SHARED_LOGIN_ALLOWLIST_OK", flush=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for line in sys.stdin:
            command = line.strip()
            if command in ("control", "tabell", "orders", "up", "denied"):
                for module in MODULES:
                    probe(module, 503 if module == command else 403 if command=="denied" else 204)
                call(SESSION, 200, owner)
            elif command == "start":
                pending = pool.submit(probe, "orders", 401)
            elif command == "logout":
                call(LOGOUT, 200, owner)
                call(SESSION, 401, owner)
            elif command == "revoked":
                pending.result(timeout=12)
                for module in MODULES:
                    probe(module, 401)
                    probe(module, 204, mobile)
                call(LOGOUT, 200, mobile)
                for module in MODULES:
                    probe(module, 401, mobile)
            else:
                raise ValueError("unexpected test command")
            print(command.upper()+"_OK", flush=True)

if __name__ == "__main__":
    assert __debug__ and sys.argv[1:] == ["--synthetic"]
    test()
