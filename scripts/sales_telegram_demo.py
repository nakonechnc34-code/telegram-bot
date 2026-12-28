"""One-shot private Telegram preview. Not started by the Sales application."""
import argparse
import html
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path
from urllib import error, request

BOT = "Wok_kerbot"
TTL = 900
DEMO_NAMES = ("Москва Сити", "Мега Белая Дача", "Щёлковская", "Кузьминки")
DEMO = (
    ("Закуски", 10, (9, 6, 3, 0)),
    ("Допы", 12, (8, 11, 4, 2)),
    ("Топпинг", 15, (16, 6, 5, 0)),
    ("Лимонады", 10, (7, 12, 0, None)),
)


class DemoError(Exception):
    def __init__(self, *args, diagnostic=None, http_status=None):
        super().__init__(*args)
        self.diagnostic = diagnostic
        self.http_status = http_status


def marker(quantity, goal):
    if quantity is None or quantity == 0:
        return " 🆘"
    if goal is not None and goal > 0 and quantity >= goal - 1:
        return " ✅"
    return " ⚠️" if 1 <= quantity < 5 else ""


def example_names(sales_names):
    """Use complete directory labels. The owner confirmed the canonical City name."""
    names = []
    for value in sales_names:
        clean = " ".join(value.split())
        if clean.casefold() in {"city", "сити", "москва сити", "москва-сити"}:
            clean = "Москва Сити"
        if clean and clean not in names:
            names.append(clean)
    preferred = [name for name in DEMO_NAMES if name in names]
    return tuple((preferred + [name for name in names if name not in preferred])[:len(DEMO_NAMES)])


def render_report(names=DEMO_NAMES):
    lines = ["<b>Рейтинг продаж с кассы</b>", "Демо · условные цифры, не рабочие данные"]
    if not names:
        lines.extend(("", "Нет активных ресторанов в справочнике Sales."))
        return "\n".join(lines)
    for category, goal, quantities in DEMO:
        lines.extend(("", f"<b>{html.escape(category)}</b> · план {goal} шт."))
        entries = zip(names, quantities)
        for name, quantity in sorted(entries, key=lambda x: (x[1] is None, -(x[1] or 0), x[0])):
            value = "Нет данных" if quantity is None else f"{quantity} шт."
            lines.append(f"{html.escape(name)} — <b>{value}</b>{marker(quantity, goal)}")
    return "\n".join(lines)


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Telegram:
    def __init__(self, token):
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            raise DemoError("В Amvera не задан корректный BOT_TOKEN.")
        self.token = token
        self.opener = request.build_opener(NoRedirect())

    def call(self, method, **body):
        req = request.Request(
            f"https://api.telegram.org/bot{self.token}/{method}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self.opener.open(req, timeout=15) as result:
                data = json.loads(result.read(1048576))
        except error.HTTPError as exc:
            raise DemoError(f"Telegram отклонил {method}: HTTP {exc.code}.",
                            diagnostic="http_error", http_status=exc.code) from None
        except TimeoutError:
            raise DemoError(f"Ответ Telegram на {method} не подтверждён.", diagnostic="timeout") from None
        except OSError as exc:
            reason = "timeout" if isinstance(getattr(exc, "reason", None), TimeoutError) else "network_error"
            raise DemoError(f"Ответ Telegram на {method} не подтверждён.", diagnostic=reason) from None
        except ValueError:
            raise DemoError(f"Ответ Telegram на {method} не подтверждён.", diagnostic="invalid_json") from None
        if not isinstance(data, dict) or data.get("ok") is not True:
            raise DemoError(f"Telegram не подтвердил {method}.", diagnostic="api_rejected")
        return data.get("result")

    def verify(self):
        identity = self.call("getMe")
        if not isinstance(identity, dict) or str(identity.get("username", "")).casefold() != BOT.casefold():
            raise DemoError(f"BOT_TOKEN относится не к @{BOT}.")
        webhook = self.call("getWebhookInfo")
        if not isinstance(webhook, dict) or webhook.get("url") != "":
            raise DemoError("У бота активен вебхук или его состояние неизвестно. Настройки не изменены.")


def find_recipient(updates, nonce, issued_at, now):
    if not isinstance(updates, list):
        raise DemoError("Telegram вернул некорректный список сообщений.")
    recipients = set()
    for update in updates:
        msg = update.get("message", {}) if isinstance(update, dict) else {}
        if msg.get("text") != f"/start {nonce}":
            continue
        chat, sender = msg.get("chat", {}), msg.get("from", {})
        chat_id, date = chat.get("id"), msg.get("date")
        if (chat.get("type") == "private" and type(chat_id) is int and chat_id > 0
                and sender.get("id") == chat_id and sender.get("is_bot") is False
                and type(date) is int and issued_at <= date <= now + 5):
            recipients.add(chat_id)
    if len(recipients) != 1:
        raise DemoError("Не найден один подтверждённый личный чат. Ничего не отправлено.")
    return recipients.pop()


def prepare(api, state):
    api.verify()
    data = {"nonce": secrets.token_urlsafe(24), "issued_at": int(time.time())}
    try:
        with os.fdopen(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
            json.dump(data, out)
    except FileExistsError:
        raise DemoError("Укажи новый файл для нового теста.") from None
    return f"https://t.me/{BOT}?start={data['nonce']}"


def send(api, state):
    claim = state.with_suffix(state.suffix + ".attempted")
    if claim.exists():
        raise DemoError("Попытка уже была. Проверь личку, повторной отправки не будет.")
    try:
        data = json.loads(state.read_text())
        nonce, issued_at = data["nonce"], data["issued_at"]
    except (OSError, ValueError, KeyError, TypeError):
        raise DemoError("Не найдена активная подготовка теста.") from None
    now = int(time.time())
    if (type(issued_at) is not int or not 0 <= now - issued_at <= TTL
            or not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}", nonce)):
        raise DemoError("Ссылка просрочена или некорректна. Ничего не отправлено.")
    api.verify()
    # Do not set offset or allowed_updates and do not consume the queue.
    recipient = find_recipient(api.call("getUpdates", timeout=0, limit=100), nonce, issued_at, now)
    try:
        os.close(os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        raise DemoError("Тест уже отправлялся или отправляется. Повтора не будет.") from None
    sent = api.call("sendMessage", chat_id=recipient, text=render_report(), parse_mode="HTML")
    if (not isinstance(sent, dict) or sent.get("chat", {}).get("id") != recipient
            or sent.get("chat", {}).get("type") != "private" or not sent.get("message_id")):
        raise DemoError("Telegram не подтвердил отправку в нужную личку. Не повторяю автоматически.")
    return "Демопост отправлен в подтверждённый личный чат."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "prepare", "send"))
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if args.action == "preview":
        print(render_report())
        return 0
    if args.state is None:
        parser.error("--state is required")
    try:
        api = Telegram(os.environ.get("BOT_TOKEN", "").strip())
        print(prepare(api, args.state) if args.action == "prepare" else send(api, args.state))
    except (DemoError, OSError) as exc:
        print(str(exc) if isinstance(exc, DemoError) else "Не удалось открыть файл теста.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
