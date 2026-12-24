"""Independent, fail-closed Vendor collector. No login automation or secrets in logs."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import re
import signal
import sys
import time
from urllib.parse import urlencode

from utils.yandex_collector_contract import MOSCOW, manifest_keys
from utils.vendor_visible_robot import visible_read, read_pending_comment, RobotError, POLL_SECONDS, TOTAL
from utils.vendor_observation_client import ObservationTransport, TransportError

STOP=False
BASE="https://vendor.yandex.ru/feedback/places"

def clock():return datetime.now(timezone.utc)

def stop(*_):
    global STOP
    STOP=True

def log(state,**counts):
    # All callers supply predefined states and aggregate counts only.
    print(json.dumps({"state":state,"checked_at":clock().isoformat(),**counts},ensure_ascii=False),flush=True)

def url(now):
    today=now.astimezone(MOSCOW).date()
    return BASE+"?"+urlencode({"from":(today-timedelta(days=1)).isoformat(),"period":"day","service":"all","to":today.isoformat()})

def setup_deadline(value,now):
    if type(value) is not str or len(value)>40:raise ValueError("invalid_setup_deadline")
    t=datetime.fromisoformat(value.replace("Z","+00:00"))
    if t.tzinfo is None or not now<t<=now+timedelta(minutes=20):raise ValueError("invalid_setup_deadline")
    return t

def manifest(value):
    m=json.loads(value)
    manifest_keys(m)
    if not 2<=len(m)<200 or len(set(m.values()))!=len(m):raise ValueError("invalid_manifest")
    return m

def cycle(page,mapping,transport,dispatch,now=clock,read=visible_read,comment_read=read_pending_comment):
    observation=read(page,mapping,now)
    result=transport.post("snapshot",observation)
    if result["visible"]!=observation["visible_total"]:raise TransportError("snapshot_count_mismatch")
    counts={"visible":result["visible"],"queued":result["queued"],"sent":0}
    if dispatch:
        for _ in range(10):
            candidate=transport.post("next",{})
            if candidate["state"]=="empty":break
            body=comment_read(page,mapping,observation,candidate)
            state=transport.post("dispatch",body)["state"]
            if state=="sent":counts["sent"]+=1
            if state=="unconfirmed":raise TransportError("delivery_unconfirmed")
            if state=="empty":break
    return counts

def wait_until(target):
    while not STOP and time.monotonic()<target:
        time.sleep(min(1,max(0,target-time.monotonic())))

def configure(profile,mode):
    if os.getuid()==0:raise ValueError("browser_requires_nonroot")
    profile=Path(profile)
    if profile.is_symlink() or not profile.is_dir() or profile.stat().st_uid!=os.getuid() or profile.stat().st_mode & 0o077:
        raise ValueError("private_profile_required")
    if mode=="run":
        if os.getenv("WOKKER_COLLECTOR_OPERATOR_APPROVED")!="1" or os.getenv("WOKKER_COLLECTOR_SOURCE_ALLOWED")!="1":
            raise ValueError("explicit_source_permission_required")
        if os.getenv("WOKKER_COLLECTOR_DISPATCH") not in ("0","1"):raise ValueError("dispatch_mode_required")
        m=manifest(os.environ["WOKKER_COLLECTOR_MANIFEST"])
        transport=ObservationTransport(os.environ["WOKKER_COLLECTOR_TOKEN"])
        return m,transport
    return None,None

def main():
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    mode=os.getenv("COLLECTOR_MODE","disabled")
    if mode not in ("preflight","setup","run"):raise ValueError("invalid_mode")
    profile=Path(os.environ["COLLECTOR_PROFILE"])
    mapping,transport=configure(profile,mode)
    deadline=setup_deadline(os.getenv("COLLECTOR_SETUP_UNTIL"),clock()) if mode=="setup" else None
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        # Never disable the sandbox or pass fingerprint/stealth options.
        browser_env={k:os.environ[k] for k in ("PATH","HOME","LANG","DISPLAY","XAUTHORITY","PLAYWRIGHT_BROWSERS_PATH") if k in os.environ}
        ctx=pw.chromium.launch_persistent_context(str(profile),headless=False,chromium_sandbox=True,accept_downloads=False,viewport={"width":1280,"height":900},env=browser_env)
        try:
            page=ctx.pages[0] if ctx.pages else ctx.new_page()
            if mode=="preflight":
                page.goto("about:blank",timeout=10000)
                log("sandbox_preflight_ok")
                return
            if mode=="setup":
                page.goto(url(clock()),wait_until="domcontentloaded",timeout=60000)
                log("manual_login_window_open")
                while not STOP and clock()<deadline:
                    page.wait_for_timeout(500)
                log("manual_login_window_closed")
                return
            first=True
            while not STOP:
                began=time.monotonic()
                target=url(clock())
                if first or page.url!=target:
                    response=page.goto(target,wait_until="domcontentloaded",timeout=60000)
                else:
                    response=page.reload(wait_until="domcontentloaded",timeout=60000)
                first=False
                if response is None or response.status!=200:raise RobotError("source_unavailable")
                page.get_by_role("heading",name=TOTAL).wait_for(state="visible",timeout=30000)
                if STOP:break
                counts=cycle(page,mapping,transport,os.getenv("WOKKER_COLLECTOR_DISPATCH")=="1")
                log("cycle_ok",**counts)
                if time.monotonic()-began>=POLL_SECONDS:raise RobotError("cycle_timeout")
                wait_until(began+POLL_SECONDS)
        finally:ctx.close()

if __name__=="__main__":
    try:main()
    except TransportError:log("wokker_unavailable_or_unconfirmed");sys.exit(2)
    except RobotError:log("source_unavailable_or_unverified");sys.exit(2)
    except Exception:log("collector_start_or_session_failed");sys.exit(2)
