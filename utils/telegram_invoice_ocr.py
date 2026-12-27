"""Owner-only Telegram invoice OCR intake. No DB, polling, or webhook registration."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from datetime import date
from io import BytesIO

import aiohttp
from PIL import Image, ImageOps

MAX_IMAGE = 8 * 1024 * 1024
MAX_EDGE = 5000
MAX_PIXELS = 10_000_000
JOB_TTL, LEASE_TTL, MODE_TTL, RECEIPT_TTL = 300, 120, 120, 86400
MAX_RECEIPTS = 4096
BOT_NAME = "Wok_kerbot"
LABEL = "Сканировать накладные"
MIMES = {"image/jpeg": "JPEG", "image/png": "PNG"}


@dataclass(frozen=True, repr=False)
class Config:
    owner: int
    token: str
    webhook: str
    worker: str

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        if env.get("WOKKER_INVOICE_OCR_ENABLED") != "1":
            return None
        owner = env.get("WOKKER_INVOICE_OCR_OWNER_ID", "")
        token = env.get("BOT_TOKEN", "")
        webhook = env.get("WOKKER_INVOICE_OCR_WEBHOOK_SECRET", "")
        worker = env.get("WOKKER_INVOICE_OCR_WORKER_TOKEN", "")
        # Explicit routing authorization is distinct from enabling the module.
        # If reminders has an established owner, never silently change it.
        if (env.get("WOKKER_INVOICE_OCR_INBOUND") != "verified_webhook"
                or not re.fullmatch(r"[1-9][0-9]{0,15}", owner)
                or int(owner) >= 2**52
                or env.get("TELEGRAM_REMINDERS_OWNER_ID", owner) != owner
                or not re.fullmatch(r"[1-9][0-9]{0,15}:[A-Za-z0-9_-]{30,80}", token)
                or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", webhook)
                or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", worker)
                or hmac.compare_digest(worker, webhook)
                or webhook in token or worker in token):
            return None
        return cls(int(owner), token, webhook, worker)


class TransportError(Exception):
    """Fixed category only. Never include a URL, response body or credential."""


def parse_json(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError
            result[k] = v
        return result

    def bad_number(_):
        raise ValueError
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=bad_number)


def valid_image(data, mime):
    if (mime not in MIMES or type(data) is not bytes or not 0 < len(data) <= MAX_IMAGE):
        return False
    if mime == "image/jpeg":
        if not (data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9")):
            return False
    elif not (data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82")):
        return False
    try:
        fmt = MIMES[mime]
        with Image.open(BytesIO(data), formats=(fmt,)) as im:
            if (im.format != fmt or not 0 < im.width <= MAX_EDGE or not 0 < im.height <= MAX_EDGE
                    or im.width * im.height > MAX_PIXELS or getattr(im, "n_frames", 1) != 1):
                return False
            im.verify()
        return True
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return False


def canonical_photo(data, mime):
    """Bounded JPEG/PNG decode -> fresh RGB PNG, no original metadata."""
    if not valid_image(data, mime):
        raise TransportError
    try:
        with Image.open(BytesIO(data), formats=(MIMES[mime],)) as source:
            source.load()
            oriented = ImageOps.exif_transpose(source)
            clean = Image.new("RGB", oriented.size, "white")
            if "A" in oriented.getbands() or "transparency" in oriented.info:
                rgba = oriented.convert("RGBA")
                clean.paste(rgba, mask=rgba.getchannel("A"))
            else:
                clean.paste(oriented.convert("RGB"))
            out = BytesIO()
            clean.save(out, format="PNG")
            result = out.getvalue()
        if not valid_image(result, "image/png"):
            raise TransportError
        return "image/png", result
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise TransportError from None


def normalize_result(result):
    fields = {"status", "number", "date", "amount", "supplier", "item_count"}
    if type(result) is not dict or set(result) != fields:
        raise ValueError
    status = result["status"]
    if status not in ("ok", "needs_review", "failed"):
        raise ValueError
    for field, limit in (("number", 80), ("supplier", 160)):
        v = result[field]
        if v is not None and (type(v) is not str or not 0 < len(v) <= limit or
                              v.strip() != v or not v.isprintable()):
            raise ValueError
    d = result["date"]
    if d is not None and (type(d) is not str or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", d)
                          or date.fromisoformat(d).isoformat() != d):
        raise ValueError
    amount = result["amount"]
    if amount is not None and (type(amount) is not str or len(amount) > 18 or
                               not re.fullmatch(r"(?:0|[1-9][0-9]{0,14})(?:\.[0-9]{1,2})?", amount)):
        raise ValueError
    count = result["item_count"]
    if count is not None and (type(count) is not int or not 0 <= count <= 10000):
        raise ValueError
    present = [result[k] is not None for k in fields - {"status"}]
    if (status == "ok" and not all(present)) or (status == "failed" and any(present)):
        raise ValueError
    return dict(result)


def render(result):
    if result["status"] == "failed":
        return "Не удалось распознать накладную. Сделайте новый снимок и повторите."
    fields = (("Номер", "number"), ("Дата", "date"), ("Поставщик", "supplier"),
              ("Сумма", "amount"), ("Количество строк", "item_count"))
    lines = ["Накладная · предварительное распознавание",
             "Требуется ручная сверка." if result["status"] == "needs_review" else "Проверьте распознанные поля."]
    for name, key in fields:
        value = result[key]
        lines.append(f"{name}: {value if value is not None else 'не определено'}")
    lines.append("Ничего не проведено и не отправлено в учётные системы.")
    return "\n".join(lines)


class Telegram:
    """Fixed official host. No getUpdates, setWebhook, redirects or retry."""
    def __init__(self, config, session):
        self.config = config
        self.session = session
        self.bot_id = int(config.token.split(":", 1)[0])
        self.verified = False

    async def call(self, method, **body):
        if method not in ("getMe", "getWebhookInfo", "sendMessage", "answerCallbackQuery", "getFile"):
            raise TransportError
        url = f"https://api.telegram.org/bot{self.config.token}/{method}"
        try:
            async with self.session.post(url, json=body, allow_redirects=False) as response:
                if response.status != 200:
                    raise TransportError
                raw = await bounded_read(response.content, 1024 * 1024)
                value = parse_json(raw)
                if type(value) is not dict or value.get("ok") is not True:
                    raise TransportError
                return value.get("result")
        except (aiohttp.ClientError, OSError, ValueError, TypeError, RecursionError, asyncio.TimeoutError):
            raise TransportError from None

    async def verify(self):
        if not self.verified:
            identity = await self.call("getMe")
            if (type(identity) is not dict or type(identity.get("id")) is not int or
                    identity["id"] != self.bot_id or identity.get("is_bot") is not True or
                    str(identity.get("username", "")).casefold() != BOT_NAME.casefold()):
                raise TransportError
            self.verified = True

    async def send(self, body, nonce=None):
        await self.verify()
        args = {"chat_id": self.config.owner, "text": body, "protect_content": True,
                "link_preview_options": {"is_disabled": True}}
        if nonce is not None:
            args["reply_markup"] = {"inline_keyboard": [[{"text": LABEL, "callback_data": "ocr:" + nonce}]]}
        sent = await self.call("sendMessage", **args)
        if (type(sent) is not dict or type(sent.get("message_id")) is not int or sent["message_id"] <= 0
                or not owner_chat(sent.get("chat"), self.config.owner)):
            raise TransportError
        return sent["message_id"]

    async def callback(self, identifier):
        await self.verify()
        if await self.call("answerCallbackQuery", callback_query_id=identifier) is not True:
            raise TransportError

    async def photo(self, candidate):
        await self.verify()
        info = await self.call("getFile", file_id=candidate["file_id"])
        path = info.get("file_path") if type(info) is dict else None
        if (type(path) is not str or not re.fullmatch(r"photos/[A-Za-z0-9_-]{1,100}\.(?:jpg|jpeg|png)", path)
                or type(info.get("file_size")) is not int or info["file_size"] != candidate["file_size"]):
            raise TransportError
        mime = "image/png" if path.endswith(".png") else "image/jpeg"
        url = f"https://api.telegram.org/file/bot{self.config.token}/{path}"
        try:
            async with self.session.get(url, allow_redirects=False) as response:
                if response.status != 200 or response.content_type not in (mime, "application/octet-stream"):
                    raise TransportError
                raw = await bounded_read(response.content, candidate["file_size"])
                if len(raw) != candidate["file_size"] or not valid_image(raw, mime):
                    raise TransportError
                return mime, raw
        except (aiohttp.ClientError, OSError, ValueError, TypeError, asyncio.TimeoutError):
            raise TransportError from None


async def bounded_read(stream, limit):
    body = bytearray()
    async for chunk in stream.iter_chunked(65536):
        if len(body) + len(chunk) > limit:
            raise ValueError
        body.extend(chunk)
    return bytes(body)


def owner_chat(chat, owner):
    return type(chat) is dict and chat.get("type") == "private" and type(chat.get("id")) is int and chat["id"] == owner


def owner_sender(sender, owner):
    return type(sender) is dict and type(sender.get("id")) is int and sender["id"] == owner and sender.get("is_bot") is False


def no_forward(msg):
    return not any(k in msg for k in (
        "forward_origin", "forward_from", "forward_from_chat", "forward_sender_name",
        "is_automatic_forward", "via_bot", "sender_chat", "reply_to_message",
        "external_reply", "quote", "media_group_id", "business_connection_id"))


def pick_photo(items):
    if type(items) is not list or not 1 <= len(items) <= 16:
        raise ValueError
    for x in items:
        if (type(x) is not dict or type(x.get("file_id")) is not str
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", x["file_id"])
                or type(x.get("file_size")) is not int or x["file_size"] <= 0
                or type(x.get("width")) is not int or type(x.get("height")) is not int
                or x["width"] <= 0 or x["height"] <= 0):
            raise ValueError
    best = max(items, key=lambda x: (x["width"] * x["height"], x["file_size"]))
    if best["file_size"] > MAX_IMAGE or max(best["width"], best["height"]) > MAX_EDGE or best["width"] * best["height"] > MAX_PIXELS:
        raise ValueError
    return best


class InvoiceOCR:
    """One bounded volatile job, one configured worker, at-most-once replies."""
    def __init__(self, config, telegram, now=time.time, monotonic=None):
        self.config = config
        self.telegram = telegram
        self.now = now
        self.ttl_now = monotonic or (time.monotonic if now is time.time else now)
        self.boot = int(now())
        self.lock = asyncio.Lock()
        self.key = secrets.token_bytes(32)
        self.receipts = {}
        self.menu = None
        self.mode = None
        self.job = None
        self.timeout_notice = False

    def _digest(self, purpose, value):
        return hmac.digest(self.key, (purpose + ":" + str(value)).encode(), hashlib.sha256).hex()

    def _cleanup(self):
        now = self.ttl_now()
        self.receipts = {k: v for k, v in self.receipts.items() if v[0] > now}
        if self.menu and self.menu[2] <= now:
            self.menu = None
        if self.mode and self.mode[1] <= now:
            self.mode = None
        if self.job and (self.job["expires"] <= now or
                         (self.job["attempts"] >= 2 and self.job["lease"] and self.job["lease_until"] <= now)):
            self.job = None
            self.timeout_notice = True

    def _reserve(self, kind, value, digest=""):
        k = self._digest(kind, value)
        if k in self.receipts or len(self.receipts) >= MAX_RECEIPTS:
            return False
        self.receipts[k] = (self.ttl_now() + RECEIPT_TTL, digest)
        return True

    async def _send(self, text, nonce=None):
        try:
            return await asyncio.wait_for(self.telegram.send(text, nonce), timeout=15)
        except (TransportError, asyncio.TimeoutError, OSError, ValueError):
            return None  # uncertain send; never retry automatically

    def _fresh(self, msg):
        stamp = msg.get("date")
        return type(stamp) is int and self.boot < stamp <= self.now() and self.now() - stamp <= MODE_TTL

    async def update(self, payload):
        async with self.lock:
            self._cleanup()
            if type(payload) is not dict or type(payload.get("update_id")) is not int or payload["update_id"] < 0:
                return
            msg = payload.get("message")
            cb = payload.get("callback_query")
            if type(msg) is dict and cb is None:
                if not (owner_chat(msg.get("chat"), self.config.owner) and
                        owner_sender(msg.get("from"), self.config.owner) and no_forward(msg) and self._fresh(msg) and
                        type(msg.get("message_id")) is int and msg["message_id"] > 0):
                    return
                text = msg.get("text")
                if text in ("/start", "/invoice_ocr") and "photo" not in msg and "document" not in msg:
                    if not self._reserve("message", msg["message_id"]):
                        return
                    nonce = secrets.token_hex(16)
                    self.mode = None
                    self.menu = None
                    sent = await self._send("WOKKER · накладные. Нажмите кнопку для одного фото.", nonce)
                    if sent:
                        self.menu = (nonce, sent, self.ttl_now() + MODE_TTL)
                    return
                # No implicit start or arbitrary file/document ingestion.
                if not self.mode or not ("photo" in msg or "document" in msg):
                    return
                if msg["date"] <= self.mode[0] or not self._reserve("message", msg["message_id"]):
                    return
                self.mode = None
                if self.job:
                    await self._send("Предыдущая накладная ещё обрабатывается.")
                    return
                if "document" in msg:
                    await self._send("Принимается одно фото JPEG/PNG, не файл или документ.")
                    return
                try:
                    candidate = pick_photo(msg["photo"])
                    mime, data = await asyncio.wait_for(self.telegram.photo(candidate), timeout=15)
                    if len(data) != candidate["file_size"]:
                        raise TransportError
                    mime, data = canonical_photo(data, mime)
                except (TransportError, asyncio.TimeoutError, OSError, ValueError, TypeError, KeyError):
                    await self._send("Фото не принято. Проверьте формат и размер; нажмите кнопку заново.")
                    return
                self.job = {"id": secrets.token_hex(16), "mime": mime, "image": data,
                            "expires": self.ttl_now() + JOB_TTL, "lease": None, "lease_until": 0, "attempts": 0}
                await self._send("Фото принято. Ожидаю распознавание.")
                return
            if type(cb) is not dict or msg is not None or not self.menu or "inline_message_id" in cb:
                return
            origin = cb.get("message")
            ident = cb.get("id")
            if (type(origin) is not dict or not owner_sender(cb.get("from"), self.config.owner)
                    or not owner_chat(origin.get("chat"), self.config.owner)
                    or type(origin.get("message_id")) is not int or origin["message_id"] != self.menu[1]
                    or type(origin.get("from")) is not dict or type(origin["from"].get("id")) is not int
                    or origin["from"].get("id") != self.telegram.bot_id
                    or origin["from"].get("is_bot") is not True
                    or cb.get("data") != "ocr:" + self.menu[0] or type(ident) is not str
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ident)
                    or not self._reserve("callback", ident)):
                return
            self.menu = None  # single use, even on an uncertain answer
            if self.job:
                await self._send("Предыдущая накладная ещё обрабатывается.")
                return
            try:
                await asyncio.wait_for(self.telegram.callback(ident), timeout=15)
            except (TransportError, asyncio.TimeoutError, OSError, ValueError):
                return
            if await self._send("Пришлите одно фото накладной в течение двух минут."):
                self.mode = (int(self.now()), self.ttl_now() + MODE_TTL)

    async def poll(self):
        async with self.lock:
            self._cleanup()
            job = self.job
            now = self.ttl_now()
            if not job or (job["lease"] and job["lease_until"] > now):
                return {"job": None}
            lifetime = min(LEASE_TTL, int(job["expires"] - now))
            if lifetime <= 0 or job["attempts"] >= 2:
                self.job = None
                self.timeout_notice = True
                return {"job": None}
            job["attempts"] += 1
            job["lease"] = secrets.token_hex(16)
            job["lease_until"] = now + lifetime
            return {"job": {"id": job["id"], "lease": job["lease"], "expires_in": lifetime,
                            "mime": job["mime"], "image_b64": base64.b64encode(job["image"]).decode("ascii")}}

    def _current(self, ident, lease):
        return (self.job is not None and self.job["id"] == ident and self.job["lease"] == lease
                and self.job["lease_until"] > self.ttl_now())

    async def ack(self, ident, lease, result):
        result = normalize_result(result)
        digest = self._digest("result", json.dumps(result, sort_keys=True, ensure_ascii=False))
        async with self.lock:
            self._cleanup()
            prior = self.receipts.get(self._digest("ack", ident + lease))
            if prior:
                return hmac.compare_digest(prior[1], digest)
            if not self._current(ident, lease) or not self._reserve("ack", ident + lease, digest):
                return False
            self.job = None  # drop all photo bytes before attempting delivery
            await self._send(render(result))
            return True

    async def fail(self, ident, lease, retryable):
        async with self.lock:
            self._cleanup()
            if not self._current(ident, lease):
                return False
            if retryable and self.job["attempts"] < 2:
                self.job["lease"] = None
                self.job["lease_until"] = 0
            else:
                self.job = None
                await self._send("Распознавание не завершилось. Сделайте новый снимок и повторите.")
            return True

    async def reap(self):
        while True:
            async with self.lock:
                self._cleanup()
                if self.timeout_notice:
                    self.timeout_notice = False
                    await self._send("Время распознавания истекло. Сделайте новый снимок и повторите.")
            await asyncio.sleep(2)

    def close(self):
        self.job = self.menu = self.mode = None
        self.receipts.clear()
        self.timeout_notice = False
