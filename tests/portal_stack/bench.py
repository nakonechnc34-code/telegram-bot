"""Full mobile Sales HTTP surface. Runs inside the portal namespace."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys
import time
from zoneinfo import ZoneInfo

from smoke import HOST, ORIGIN, SESSION, OVERVIEW, send, https

JARS = Path("/tmp/stack-jars")
REFERENCE = Path("/tmp/stack-parity")
BASELINE = Path("/tmp/original")
API = "/api/portal/sales/"
TODAY = datetime.now(ZoneInfo("Europe/Moscow")).date()
TODAY_BODY = {"period": "1d", "mobile_summary": True, "channel": "all"}
DATE = {"date_from": str(TODAY-timedelta(days=7)), "date_to": str(TODAY-timedelta(days=1))}
CASES = {
    "directory": ("restaurants", None),
    "preview": ("home-preview", {}),
    "today": ("overview", TODAY_BODY),
    "refresh": ("overview", dict(TODAY_BODY, mobile_refresh=True)),
    "selection": ("overview", dict(TODAY_BODY, restaurant_keys=["f01", "f03"])),
    "plan": ("plans", dict(DATE, channel="all")),
    "hall": ("plans", dict(DATE, channel="hall", restaurant_keys=["f03"])),
    "rating": ("rating", dict(DATE, category="topping", restaurant_keys=[])),
}
for days in (7, 30, 90):
    if days != 90:
        CASES[f"rolling{days}"] = ("overview", dict(TODAY_BODY, period=f"{days}d"))
    else:
        CASES["rolling90"] = ("overview", dict(TODAY_BODY, period="custom", date_from=str(TODAY-timedelta(days=89)), date_to=str(TODAY)))
    CASES[f"history{days}"] = ("overview", dict(TODAY_BODY, period="custom",
        date_from=str(TODAY-timedelta(days=days)), date_to=DATE["date_to"]))


def login():
    secret = sys.stdin.read().strip()

    def account(n, mobile=True):
        jar = {}
        send(jar, "/api/portal/" + ("mobile/" if mobile else "") + "login",
             {"login": f"lab{n:02}", "password": secret})
        assert jar[SESSION].startswith("m.") == mobile
        return jar

    jars = [account(i) for i in range(1, 5)]
    assert len({j[SESSION] for j in jars}) == len(jars)
    assert send(jars[0], "/api/portal/launch", {"destination":"/sales/mobile"}, status=303) == "/sales/mobile"
    assert b"app.js" in send(jars[0], "/sales/mobile")
    denied = account(24)
    for path, body in CASES.values():
        send(denied, API + path, body, status=403)
    for n in (21, 25):
        jar = account(n)
        assert len(send(jar, OVERVIEW, TODAY_BODY)["restaurants"]) == 18
        send(jar, OVERVIEW, dict(TODAY_BODY, restaurant_keys=["closed"]), status=403)
    desktop = account(21, False)
    body = {"period": "1d", "live_turnover": "include"}
    data = send(desktop, "/api/sales/dashboard", body, desktop=True)["data"]
    assert {r["key"] for r in data["by_restaurant"]} == {"f01", "f02", "f03"}
    send(desktop, "/api/sales/dashboard", dict(body, restaurant_key="f04"), desktop=True, status=403)
    send(jars[0], OVERVIEW, dict(TODAY_BODY, restaurant_keys=["f01", "f01"]), status=400)
    send(jars[0], API+"plans", dict(DATE, restaurant_key="closed"), status=403)
    send(jars[0], API+"rating", dict(DATE, category="topping", restaurant_keys=["office"]), status=403)
    send(jars[0], "/api/sales/android-mobile/overview", TODAY_BODY, status=404)
    send(jars[0], "/api/sales/login", {}, status=404)
    JARS.touch(mode=0o600)
    JARS.write_text(json.dumps(jars))
    print("ROLE_OK mobile TU=18 standards=18 desktop TU=3 no-grant=403 separate-login=404")


def lane(jar, offset, reference, rounds):
    client = https()
    client.timeout = 90
    headers = {"Host": HOST, "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin",
               "Content-Type": "application/json", "Cookie": SESSION + "=" + jar[SESSION]}
    expected, samples = {}, []
    try:
        client.connect()
        items = list(CASES.items())
        for _ in range(rounds):
            for name, (path, body) in items[offset:] + items[:offset]:
                raw = json.dumps(body).encode() if body is not None else None
                start = time.perf_counter()
                client.request("GET" if raw is None else "POST", API + path, raw, headers)
                result = client.getresponse()
                data = result.read()
                elapsed = (time.perf_counter()-start)*1000
                assert result.status == 200 and result.headers["Cache-Control"] == "no-store", (name, result.status)
                payload = json.loads(data)
                if name == "rating":
                    assert payload["configured"] and len(payload["rows"]) == 18
                    assert all(r["quantity"] == 35 for r in payload["rows"])
                if name == "plan":
                    assert not payload["data"]["can_edit"] and len(payload["data"]["restaurants"]) == 18
                if name == "selection":
                    assert {r["key"] for r in payload["restaurants"]} == {"f01","f03"}
                expected[name] = sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
                if reference:
                    assert reference[name] == expected[name], name
                samples.append((name, round(elapsed, 3)))
    finally:
        client.close()
    return expected, samples


def main(mode):
    if mode == "login":
        login()
        return
    jars = json.loads(JARS.read_text())
    if mode == "parity":
        BASELINE.touch(exist_ok=False)
        try:
            expected, first = lane(jars[0], 0, None, 1)
            print("REFERENCE_MS", json.dumps(first))
        finally:
            BASELINE.unlink()
        REFERENCE.write_text(json.dumps(expected))
    if mode in ("read", "cold", "parity", "raw", "split"):
        ref = json.loads(REFERENCE.read_text())
    if mode in ("read", "cold", "parity"):
        _, values = lane(jars[0], 0, ref, 1)
        if mode == "cold":
            print("COLD_MS", json.dumps(values))
        print("PARITY_OK", len(ref))
    elif mode in ("raw", "split"):
        if mode == "raw":
            BASELINE.touch(exist_ok=False)
        try:
            with ThreadPoolExecutor(len(jars)) as pool:
                tasks = [pool.submit(lane, jar, 3*i, ref, 1) for i, jar in enumerate(jars)]
                print(json.dumps([item for task in tasks for item in task.result()[1]]))
        finally:
            if mode == "raw":
                BASELINE.unlink()
    elif mode == "down":
        assert send(jars[0], "/api/portal/session")["ok"]
        for path, body in CASES.values():
            send(jars[0], API+path, body, status=503)
        print("DOWN_OK")
    elif mode == "denied":
        assert send(jars[1], "/api/portal/session")["ok"]
        send(jars[1], OVERVIEW, TODAY_BODY, status=403)
        print("PERMISSION_REVOKED_OK")
    elif mode == "revoke":
        for jar in jars:
            old = dict(jar)
            send(jar, "/api/portal/logout", {})
            send(old, OVERVIEW, TODAY_BODY, status=401)
        print("REVOKED_OK")
    else:
        raise ValueError()


if __name__ == "__main__":
    main(sys.argv[1])
