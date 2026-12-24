"""Run read-only Vendor observation prototype in an ordinary isolated browser.

The initial sign-in and filter selection are manual; no password or session
export, no provider API, no headless/stealth override, no Telegram.
"""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import secrets
import sys
import tempfile
import time
from utils.vendor_visible_robot import LocalRobot, RobotError, visible_read, POLL_SECONDS

def clock():return datetime.now(timezone.utc)

def main(argv=None):
    cli=argparse.ArgumentParser(description="WOKKER Vendor visible observation prototype")
    cli.add_argument("--manifest",type=Path,required=True,help="Local JSON object: WOKKER restaurant key -> exact Vendor address")
    cli.add_argument("--permit-rendered-read",action="store_true",help="Authorized operator confirms permitted use")
    cli.add_argument("--watch",action="store_true",help="Bounded five-minute diagnostic run, only if provider permits")
    cli.add_argument("--max-cycles",type=int,default=12)
    a=cli.parse_args(argv)
    if (not sys.stdin.isatty() or not sys.stdout.isatty() or not a.permit_rendered_read or not 1<=a.max_cycles<=12):
        print("STOP: интерактивное разрешение и точный реестр обязательны",file=sys.stderr);return 2
    try:
        mapping=json.loads(a.manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(mapping,dict) or not 2<=len(mapping)<=200 or not all(isinstance(v,str) for v in mapping.values()):
            raise RobotError("manifest_invalid")
        if input("Вы уполномочены компанией и подтвердили, что такой режим разрешён поставщиком? Введите ДА: ").strip()!="ДА":
            raise RobotError("permission_required")
        robot=LocalRobot(mapping,secrets.token_bytes(32))
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory(prefix="wokker-vendor-observation-") as directory,sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(directory,headless=False)
            try:
                page=ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto("https://vendor.yandex.ru/feedback/places",wait_until="domcontentloaded",timeout=30000)
                print("Войдите вручную. Выберите На рестораны, За день, Все сервисы, Все оценки/комментарии/статусы и только действующие точки.")
                if input("Готово? Введите ДА: ").strip()!="ДА":raise RobotError("operator_stopped")
                for i in range(a.max_cycles if a.watch else 1):
                    begun=time.monotonic()
                    if i:
                        response=page.reload(wait_until="domcontentloaded",timeout=30000)
                        if response is None or response.status!=200:raise RobotError("reload_unavailable")
                        page.get_by_role("heading",name=__import__('re').compile(r"^Всего \d+ отзыв")).wait_for(state="visible",timeout=30000)
                    observation=visible_read(page,mapping,clock)
                    result=robot.accept(observation,clock())
                    print(json.dumps(result,ensure_ascii=False),flush=True)
                    if i+1<(a.max_cycles if a.watch else 1):
                        elapsed=time.monotonic()-begun
                        if elapsed>=POLL_SECONDS:raise RobotError("cycle_timeout")
                        time.sleep(POLL_SECONDS-elapsed)
            finally:ctx.close()
        return 0
    except (KeyboardInterrupt,EOFError):
        print("STOP: остановлено оператором",file=sys.stderr);return 2
    except RobotError as exc:
        print("STOP: "+str(exc),file=sys.stderr);return 2
    except Exception:
        print("STOP: не удалось подтвердить источник. Ничего не отправлено.",file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())
