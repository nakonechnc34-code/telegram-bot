"""One explicitly supervised, read-only Vendor check on the dedicated Linux VPS.

No daemon, timer, service tokens, WOKKER transport, page screenshots, or sends.
"""
import argparse
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path
try:import pwd
except ImportError:pwd=None
import re
import sys
from urllib.parse import urlsplit,urlencode

from utils.vendor_visible_robot import RobotError,visible_read,supervised_summary,TOTAL
from utils.yandex_collector_contract import manifest_keys,MOSCOW
from utils.vendor_vps_diagnostic import DurableDiagnostic,private,local_lock,health_write,SAFE_ERRORS

URL="https://vendor.yandex.ru/feedback/places"

def clock():return datetime.now(timezone.utc)

def check_sandbox(text):
    if type(text) is not str or len(text)>20000:raise RobotError("sandbox_unverified")
    for label in ("PID namespaces","Network namespaces","Seccomp-BPF sandbox"):
        if not re.search(r"(?im)^\s*"+re.escape(label)+r"\s+Yes\s*$",text):
            raise RobotError("sandbox_unverified")
    if not re.search(r"(?im)^\s*You are adequately sandboxed\.?\s*$",text):
        raise RobotError("sandbox_unverified")

def require_operator(args):
    if (sys.platform!="linux" or os.geteuid()==0
            or pwd.getpwuid(os.geteuid()).pw_name!="wokker-browser"
            or not sys.stdin.isatty() or not sys.stdout.isatty()
            or not re.fullmatch(r":[0-9]+(?:\.[0-9]+)?",os.getenv("DISPLAY",""))
            or not args.permit_rendered_read):
        raise RobotError("noninteractive")
    if input("Вы уполномочены компанией и подтвердили, что такой видимый ручной режим разрешён поставщиком? Введите ДА или YES: ").strip() not in ("ДА","YES"):
        raise RobotError("permission_required")

def load_mapping(path):
    try:
        private(path)
        if path.stat().st_size>100_000:raise ValueError
        def unique(rows):
            out={}
            for k,v in rows:
                if k in out:raise ValueError
                out[k]=v
            return out
        mapping=json.loads(path.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
        manifest_keys(mapping)
        if not 2<=len(mapping)<=200 or len(set(mapping.values()))!=len(mapping):
            raise ValueError
        return mapping
    except Exception:raise RobotError("manifest_invalid") from None

def rolling_url(now):
    today=now.astimezone(MOSCOW).date()
    return URL+"?"+urlencode({"from":(today-timedelta(days=1)).isoformat(),"period":"day","service":"all","to":today.isoformat()})

def approve_summary(value):
    print(json.dumps(value,ensure_ascii=False,sort_keys=True),flush=True)
    if not value["verified"]:raise RobotError("point_scope_changed")
    if input("Подтверждаете одну проверку этих дат, ресторанов и обоих сервисов? Введите ДА или YES: ").strip() not in ("ДА","YES"):
        raise RobotError("operator_stopped")

def browser_read(profile,mapping,rolling=False):
    # No --no-sandbox, headless, ignore TLS errors, profile copying or network interception.
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(str(profile),channel="chrome",headless=False,
                chromium_sandbox=True,ignore_https_errors=False,accept_downloads=False)
            try:
                ctx.set_default_timeout(15000)
                diag=ctx.new_page()
                try:
                    diag.goto("chrome://sandbox",wait_until="domcontentloaded",timeout=15000)
                    check_sandbox(diag.locator("body").inner_text(timeout=15000))
                finally:diag.close()
                if len(ctx.pages)>1:raise RobotError("browser_unavailable")
                page=ctx.pages[0] if ctx.pages else ctx.new_page()
                response=page.goto(rolling_url(clock()) if rolling else URL,wait_until="domcontentloaded",timeout=30000)
                if response is None or response.status!=200:raise RobotError("source_unavailable")
                u=urlsplit(page.url)
                if u.scheme!="https" or u.hostname!="vendor.yandex.ru" or u.port not in (443,None):
                    raise RobotError("login_or_origin_changed")
                if rolling:
                    page.get_by_role("heading",name=TOTAL).wait_for(state="visible",timeout=30000)
                    supervised_summary(page,mapping,clock,approve_summary)
                else:
                    print("В открытом обычном Chrome проверьте ресторанный раздел: За день, Все сервисы (Еда и Деливери), все оценки, комментарии, статусы и только действующие точки. Не вводите пароль из терминала.")
                    if input("Готово к одному видимому чтению? Введите ДА или YES: ").strip() not in ("ДА","YES"):raise RobotError("operator_stopped")
                if len(ctx.pages)!=1 or ctx.pages[0]!=page:raise RobotError("browser_unavailable")
                return visible_read(page,mapping,clock)
            finally:ctx.close()
    except RobotError:raise
    except Exception:raise RobotError("browser_unavailable") from None

def main(argv=None):
    parser=argparse.ArgumentParser(description="WOKKER Vendor VPS: one supervised read-only diagnostic")
    parser.add_argument("--profile-dir",type=Path,required=True)
    parser.add_argument("--state-dir",type=Path,required=True)
    parser.add_argument("--manifest",type=Path,required=True)
    parser.add_argument("--permit-rendered-read",action="store_true")
    parser.add_argument("--rolling-url",action="store_true",help="Open previously observed ordinary rolling visible URL; require terminal scope confirmation")
    args=parser.parse_args(argv)
    old_umask=os.umask(0o077)
    state=None;lock=None;durable=None
    code=None
    try:
        require_operator(args)
        state=private(args.state_dir,True)
        lock=local_lock(state)
        profile=private(args.profile_dir,True)
        if profile==state or profile in state.parents or state in profile.parents:
            raise RobotError("profile_invalid")
        mapping=load_mapping(args.manifest)
        durable=DurableDiagnostic(state,mapping)
        observation=browser_read(profile,mapping,True) if args.rolling_url else browser_read(profile,mapping)
        result=durable.accept(observation,clock())
        health=health_write(state,"passed",clock(),result)
        print(json.dumps(health,ensure_ascii=False,sort_keys=True),flush=True)
        return 0
    except (KeyboardInterrupt,EOFError):
        code="operator_stopped"
    except RobotError as exc:
        code=str(exc) if str(exc) in SAFE_ERRORS else "unexpected_error"
    except Exception:
        code="unexpected_error"
    finally:
        if durable is not None:durable.close()
        if lock is not None:
            try:
                if code is not None:health_write(state,"stopped",clock(),error=code)
            except Exception:pass
            finally:os.close(lock)
        os.umask(old_umask)
    print("STOP: "+code,file=sys.stderr,flush=True)
    return 2

if __name__=="__main__":raise SystemExit(main())
