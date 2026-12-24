"""Run one operator-assisted visible-source proof, not an unattended worker.

Install isolated Playwright/browser only on user-approved local machine.
No password/token/cookie export, no storageState, no remote browser attach.
"""
import argparse
import getpass
import json
from pathlib import Path
import re
import sys
import tempfile
import warnings
from utils.yandex_ui_browser import DriverError,vendor_preflight,maps_preflight,ordinary_reload


def confirm(text):
    if input(text+" (введите ДА): ").strip()!="ДА":raise DriverError("owner_confirmation_required")


def hidden_key():
    with warnings.catch_warnings():
        warnings.simplefilter("error",getpass.GetPassWarning)
        raw=getpass.getpass("Отдельный локальный HMAC ключ (64 hex, не пароль/токен): ")
    if not re.fullmatch(r"[a-fA-F0-9]{64}",raw):raise DriverError("stable_local_key_required")
    return bytes.fromhex(raw)


def main(argv=None):
    p=argparse.ArgumentParser(description="WOKKER: one-shot operator-visible proof only; no upload or auto-poll")
    p.add_argument("--source",choices=("vendor","maps"),required=True)
    p.add_argument("--expected-points",type=int,default=15)
    p.add_argument("--card")
    p.add_argument("--reload-once",action="store_true",help="With separate manual confirmation, one ordinary reload")
    p.add_argument("--permit-rendered-read",action="store_true",help="Operator confirms actual provider permission")
    a=p.parse_args(argv)
    if not a.permit_rendered_read or not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Остановлено: нужен обычный интерактивный запуск и подтверждение доступа.",file=sys.stderr);return 2
    if a.source=="maps" and (not a.card or not re.fullmatch(r"[1-9][0-9]{0,18}",a.card)):
        print("Остановлено: нужна точная карточка из подтверждённой карты ресторанов.",file=sys.stderr);return 2
    if a.source=="vendor" and not 1<=a.expected_points<=200:return 2
    try:
        confirm("Вы подтвердили право партнёра/владельца и разрешение поставщика на чтение видимых данных?")
        confirm("Создать временный отдельный обычный браузер для этой проверки? Входите вручную; ничего не отправляется")
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory(prefix="wokker-visible-proof-") as directory,sync_playwright() as pw:
            # Ephemeral ordinary headed browser; do NOT attach to user's
            # regular profile, export cookies, save storageState or use CDP.
            ctx=pw.chromium.launch_persistent_context(directory,headless=False)
            try:
                page=ctx.pages[0] if ctx.pages else ctx.new_page()
                initial="https://vendor.yandex.ru/feedback/places" if a.source=="vendor" else "https://yandex.com/maps/org/"+a.card+"/reviews/"
                # Open ordinary documented page, one navigation only.
                try:page.goto(initial,wait_until="domcontentloaded",timeout=30000)
                except Exception:raise DriverError("source_unavailable") from None
                if a.source=="vendor":
                    print("Войдите вручную при необходимости. Откройте «Отзывы → На рестораны», все рестораны, «Все сервисы», «Все оценки», «Все комментарии», «Все статусы». Выберите период. Оставьте видимым число выбранных точек 15/15/точный текущий реестр и бесплатный общий счётчик.")
                else:
                    print("Откройте обычное меню «Поделиться» у одного отзыва выбранной карточки и оставьте видимой ссылку Telegram. Не нажимайте Telegram.")
                print("Если появилась CAPTCHA, запрет активности, ограничение подписки или окно уведомлений, ничего не обходите и остановите проверку.")
                confirm("Обычная страница открыта, источник и видимые признаки точны, ограничений нет?")
                if a.reload_once:
                    confirm("Выполнить один обычный reload без повторов?")
                    ordinary_reload(page,a.source,a.card)
                    confirm("После reload нужные фильтры/точная карточка видны снова? Для Карт вручную откройте Share ещё раз")
                key=hidden_key() if a.source=="maps" else None
                result=maps_preflight(page,a.card,key) if a.source=="maps" else vendor_preflight(page,a.expected_points)
                # No guest or session data. Counts are visible proof only,
                # not an ingestion snapshot. No save/upload/scheduler.
                print(json.dumps(result,ensure_ascii=False,indent=2))
                key=None
            finally:ctx.close()
        return 0
    except (DriverError,EOFError,KeyboardInterrupt,getpass.GetPassWarning):
        print("Остановлено: источник или его видимые признаки не подтверждены. Ничего не отправлено.",file=sys.stderr);return 2
    except Exception:
        print("Остановлено: браузер проверки недоступен. Никаких данных не отправлено.",file=sys.stderr);return 2


if __name__=="__main__":raise SystemExit(main())
