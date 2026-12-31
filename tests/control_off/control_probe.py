"""Exercise the actual TLS portal with a persistent cookie jar on its tmpfs."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import time

from contract import REGISTRY, REPORT
from control_peer import exchange
from smoke import send, SESSION

JARS = Path("/tmp/control-sessions")
REFERENCE = Path("/tmp/control-report-hash")
DESKTOP = "/control"
MOBILE = "/mobile/control"
BLOCKED = ("/api/control/login", "/api/control/checks/photos", "/api/control/checks/report/photo",
           "/api/control/checks/operational/pdf", "/api/control/checks/operational/download",
           "/api/control/checks/complete")
DONE = {"mode": "completed"}


def login():
    password = sys.stdin.read().strip()
    jars = {}
    for key, n in (("owner", 1), ("hr", 2), ("tu", 21), ("mobile", 21), ("us", 27), ("standards", 25)):
        mobile = key in ("mobile", "standards")
        jar = {}
        send(jar, "/api/portal/" + ("mobile/" if mobile else "") + "login",
             {"login": f"lab{n:02}", "password": password})
        assert jar[SESSION].startswith("m.") == mobile
        jars[key] = jar
    JARS.touch(mode=0o600)
    JARS.write_text(json.dumps(jars))


def launch(jar):
    assert send(jar, "/api/portal/launch", {"destination": MOBILE}, status=303) == MOBILE


async def private():
    payload = b'[{"user_id":21},"territory",{"mode":"completed"}]'
    status, _, proof = await exchange(REGISTRY, payload)
    assert status == 200
    for bad in (proof, ""):
        assert (await exchange(REGISTRY, payload, override=bad))[0] == 403
    for path in BLOCKED:
        assert (await exchange(path, payload))[0] == 404


def check(jars, mode):
    tu, mobile = jars["tu"], jars["mobile"]
    assert send(tu, "/api/portal/session")["ok"] and send(mobile, "/api/portal/session")["ok"]
    if mode == "down":
        for jar in (tu, mobile):
            send(jar, REGISTRY, DONE, status=503)
            send(jar, REPORT, {"id": "1"}, status=503)
        print("DOWN_OK desktop/mobile 503 portal sessions alive")
        return
    if mode == "revoked":
        send(jars["hr"], REGISTRY, DONE, status=401)
        send(jars["us"], REGISTRY, DONE, status=401)
        send(tu, REPORT, {"id": "1"}, status=404)
        assert not send(tu, REGISTRY, DONE)["checks"]
        print("REVOKED_OK live session and territory")
        return
    if mode == "first":
        assert b'name="wokker-portal" content="control"' in send(jars["owner"], DESKTOP)
        assert b'name="wokker-portal" content="control"' in send(jars["hr"], DESKTOP)
        send({}, DESKTOP, status=404)
        send(tu, DESKTOP, status=404)
        send(mobile, MOBILE, status=303)
        launch(mobile)
        page = send(mobile, MOBILE)
        assert b"data-portal-control-readonly" in page and b'type="password"' not in page
        assert "__Secure-wokker_portal_control_mobile" not in mobile
        send({}, REGISTRY, DONE, status=401)
        send({}, REPORT, {"id": "1"}, status=401)
        send(tu, REGISTRY, DONE, status=401, origin="https://invalid.example")
        send({}, REGISTRY, DONE, status=403, extra_headers={"Authorization": "Bearer " + "x"*43})
        send(tu, REGISTRY, dict(DONE, scope="network"), status=400)
        for path in BLOCKED:
            send(jars["owner"], path, {"id": "1"}, status=404)
        asyncio.run(private())
        for client, jar in (("desktop", tu), ("mobile", mobile)):
            samples = []
            for _ in range(20):
                before = time.perf_counter()
                send(jar, REGISTRY, DONE)
                samples.append(1000*(time.perf_counter()-before))
            samples.sort()
            print("REGISTRY_MS", client, "n=20", "p50", round(samples[9], 2), "p95", round(samples[18], 2))
        print("BYPASS_DENIED origin, bearer, missing cookie, scope, missing/replayed proof")
        print("PHOTO_PDF_HOLD metadata/content/PDF denied on both boundaries")

    sample = []
    start = time.perf_counter()
    for role, expected in (("owner", {"1", "2"}), ("hr", {"1", "2"}), ("tu", {"1"}),
                           ("mobile", {"1", "2"}), ("standards", {"1", "2"})):
        result = send(jars[role], REGISTRY, DONE)
        assert {item["id"] for item in result["checks"]} == expected, role
        sample.append(result)
    send(jars["us"], REGISTRY, DONE, status=403)
    send(jars["standards"], REGISTRY, {"mode": "pending"}, status=403)
    send(tu, REPORT, {"id": "2"}, status=404)
    for jar in (tu, mobile):
        assert [x["id"] for x in send(jar, REGISTRY, {"mode": "pending"})["checks"]] == ["3"]
    for ident in ("4", "5", "6", "7", "8"):
        send(jars["owner"], REPORT, {"id": ident}, status=404)
    for jar, ident in ((tu, "1"), (mobile, "2")):
        result = send(jar, REPORT, {"id": ident})
        assert result["sections"][0]["passed"] == 1 and result["sections"][0]["score"] == 100
        sample.append(result)
    raw = json.dumps(sample, sort_keys=True)
    assert not any(word in raw for word in ("PRIVATE_", "Hidden", "photo_id", "guest_id", "uploaded_by"))
    digest = hashlib.sha256(raw.encode()).hexdigest()
    if mode == "first":
        REFERENCE.write_text(digest)
    assert digest == REFERENCE.read_text()
    print("CONTROL_OK", mode, "desktop TU=1 mobile TU=2 hash", digest,
          "probe_ms", round(1000*(time.perf_counter()-start)))


def browser(jars):
    # Transport browser requests over docker exec stdin/stdout, without
    # exposing a listening port, cookie, login or session key to the browser.
    for line in sys.stdin:
        mobile, path, body = json.loads(line)
        jar = jars["mobile" if mobile else "owner"]
        if path == MOBILE:
            launch(jar)
        if path in (REGISTRY, REPORT):
            result = json.dumps(send(jar, path, body))
        else:
            assert path in (DESKTOP, MOBILE, "/control.css", "/control.js", "/control-report-v3.js", "/portal-pilot.css", "/portal-pilot/control.css",
                            "/portal-pilot/control.js", "/control-mobile-v3.css", "/control-report-v3.css",
                            "/control-mobile-v3.js")
            result = send(jar, path).decode()
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "login":
        login()
    else:
        jars = json.loads(JARS.read_text())
        if action == "browser":
            browser(jars)
        else:
            check(jars, action)
