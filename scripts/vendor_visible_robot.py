"""Run read-only Vendor observation prototype in an ordinary isolated browser.

The initial sign-in and filter selection are manual; no password or session
export, no provider API, no headless/stealth override. Optional separate WOKKER transport is explicitly gated.
"""
import argparse
import getpass
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from utils.vendor_visible_robot import LocalRobot, RobotError, visible_read, read_pending_comment, POLL_SECONDS
from utils.vendor_observation_outbox import ObservationOutbox
from utils.vendor_observation_client import ObservationTransport,TransportError

def clock():return datetime.now(timezone.utc)

def local_outbox_key(directory):
    # This directory and its files must stay private to the authorized operator.
    directory.mkdir(mode=0o700,parents=False,exist_ok=True)
    if directory.is_symlink() or not directory.is_dir():raise RobotError("outbox_directory_invalid")
    if os.name!="nt" and directory.stat().st_mode & 0o077:raise RobotError("outbox_directory_not_private")
    path=directory/"identity.key"
    flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_NOFOLLOW",0)
    try:
        fd=os.open(path,flags,0o600)
        with os.fdopen(fd,"wb") as file:file.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    if path.is_symlink() or not path.is_file():raise RobotError("outbox_key_invalid")
    if os.name!="nt" and path.stat().st_mode & 0o077:raise RobotError("outbox_key_not_private")
    key=path.read_bytes()
    if len(key)!=32:raise RobotError("outbox_key_invalid")
    return key

def main(argv=None):
    cli=argparse.ArgumentParser(description="WOKKER Vendor visible observation prototype")
    cli.add_argument("--manifest",type=Path,required=True,help="Local JSON object: WOKKER restaurant key -> exact Vendor address")
    cli.add_argument("--permit-rendered-read",action="store_true",help="Authorized operator confirms permitted use")
    cli.add_argument("--watch",action="store_true",help="Bounded five-minute diagnostic run, only if provider permits")
    cli.add_argument("--max-cycles",type=int,default=12)
    cli.add_argument("--outbox-dir",type=Path,help="Prepare durable observations in a private local directory; no sending")
    cli.add_argument("--display-names",type=Path,help="JSON object of the exact restaurant keys to WOKKER display names")
    cli.add_argument("--binding-revision",help="Exact owner-bound destination revision from an authorized server adapter")
    cli.add_argument("--server-submit",action="store_true",help="Submit validated observations to the explicitly configured WOKKER endpoint")
    cli.add_argument("--server-dispatch",action="store_true",help="Request delivery only through the gated verified WOKKER Telegram binding")
    a=cli.parse_args(argv)
    if a.server_dispatch and not a.server_submit:cli.error("--server-dispatch requires --server-submit")
    if bool(a.outbox_dir)!=bool(a.display_names) or bool(a.outbox_dir)!=bool(a.binding_revision):
        print("STOP: для очереди нужны все три настройки",file=sys.stderr);return 2
    if (not sys.stdin.isatty() or not sys.stdout.isatty() or not a.permit_rendered_read or not 1<=a.max_cycles<=12):
        print("STOP: интерактивное разрешение и точный реестр обязательны",file=sys.stderr);return 2
    queue=None
    try:
        mapping=json.loads(a.manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(mapping,dict) or not 2<=len(mapping)<=200 or not all(isinstance(v,str) for v in mapping.values()):
            raise RobotError("manifest_invalid")
        if input("Вы уполномочены компанией и подтвердили, что такой режим разрешён поставщиком? Введите ДА: ").strip()!="ДА":
            raise RobotError("permission_required")
        robot=LocalRobot(mapping,secrets.token_bytes(32))
        transport=ObservationTransport(getpass.getpass("Отдельный токен WOKKER (не пароль Яндекса): ")) if a.server_submit else None
        if a.outbox_dir:
            key=local_outbox_key(a.outbox_dir)
            names=json.loads(a.display_names.read_text(encoding="utf-8-sig"))
            db_path=a.outbox_dir/"observations.sqlite"
            if db_path.is_symlink():raise RobotError("outbox_database_invalid")
            queue=ObservationOutbox(db_path,mapping,names,key,a.binding_revision)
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
                    if queue is not None:
                        result["durable_queue"]=queue.accept(observation,clock())
                    if transport is not None:
                        result["server"]=transport.post("snapshot",observation)
                        if a.server_dispatch:
                            outcomes={}
                            for _ in range(10):
                                candidate=transport.post("next",{})
                                if candidate["state"]=="empty":
                                    outcomes["empty"]=1;break
                                body=read_pending_comment(page,mapping,observation,candidate)
                                state=transport.post("dispatch",body)["state"]
                                outcomes[state]=outcomes.get(state,0)+1
                                if state in ("empty","unconfirmed"):break
                            result["dispatch"]=outcomes
                    print(json.dumps(result,ensure_ascii=False),flush=True)
                    if i+1<(a.max_cycles if a.watch else 1):
                        elapsed=time.monotonic()-begun
                        if elapsed>=POLL_SECONDS:raise RobotError("cycle_timeout")
                        time.sleep(POLL_SECONDS-elapsed)
            finally:ctx.close()
        return 0
    except (KeyboardInterrupt,EOFError):
        print("STOP: остановлено оператором",file=sys.stderr);return 2
    except (RobotError,TransportError) as exc:
        print("STOP: "+str(exc),file=sys.stderr);return 2
    except Exception:
        print("STOP: не удалось завершить проверку. Статус отправки не подтверждён.",file=sys.stderr);return 2
    finally:
        if queue is not None:queue.close()
if __name__=="__main__":raise SystemExit(main())
