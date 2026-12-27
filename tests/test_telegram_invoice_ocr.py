"""Synthetic only: real HTTPS routing, fake Bot API and no Windows/network side effects."""
import asyncio
import base64
import json
import ssl
import subprocess
from io import BytesIO

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image
import pytest

from routes.telegram_invoice_ocr import KEY, PREFIX, ROUTES, install, create_app
from utils.telegram_invoice_ocr import Config, InvoiceOCR, Telegram, TransportError, normalize_result, valid_image, canonical_photo


OWNER, BOT = 721, 302
TOKEN = f"{BOT}:" + "a" * 36
WEBHOOK, WORKER = "b" * 43, "c" * 43
CONFIG = Config(OWNER, TOKEN, WEBHOOK, WORKER)
RESULT = {"status": "ok", "number": "DEMO-0008", "date": "2026-12-27",
          "amount": "240.00", "supplier": "Тестовый поставщик", "item_count": 2}


def raster(fmt="JPEG", size=(12, 12)):
    buf = BytesIO()
    Image.new("RGB", size).save(buf, fmt)
    return buf.getvalue()


class Clock:
    def __init__(self):
        self.value = 100000

    def __call__(self):
        return self.value

    def advance(self, seconds=1):
        self.value += seconds


class FakeBot:
    bot_id = BOT

    def __init__(self):
        self.sent, self.callbacks, self.downloads = [], [], []
        self.image = raster()
        self.mime = "image/jpeg"
        self.fail_send = False

    async def send(self, body, nonce=None):
        self.sent.append((body, nonce))
        if self.fail_send:
            raise TransportError
        return len(self.sent)

    async def callback(self, identifier):
        self.callbacks.append(identifier)

    async def photo(self, candidate):
        self.downloads.append(candidate["file_id"])
        return self.mime, self.image


def msg(clock, identifier, **fields):
    return {"update_id": identifier, "message": {"message_id": identifier,
            "date": int(clock()), "chat": {"type": "private", "id": OWNER},
            "from": {"id": OWNER, "is_bot": False}, **fields}}


def callback(clock, bot, data, **fields):
    return {"update_id": 800, "callback_query": {
        "id": "test_cb_800", "from": {"id": OWNER, "is_bot": False}, "data": data,
        "message": {"message_id": len(bot.sent), "date": int(clock()),
                    "chat": {"type": "private", "id": OWNER},
                    "from": {"id": BOT, "is_bot": True}}, **fields}}


def photo(clock, bot, identifier=3, **fields):
    return msg(clock, identifier, photo=[{"file_id": "test_file", "width": 12,
                "height": 12, "file_size": len(bot.image)}], **fields)


async def select(service, clock, bot, identifier=1):
    clock.advance()
    await service.update(msg(clock, identifier, text="/invoice_ocr"))
    nonce = bot.sent[-1][1]
    assert nonce and len(nonce) == 32
    clock.advance()
    cb = callback(clock, bot, "ocr:" + nonce)
    cb["callback_query"]["id"] = f"callback_{identifier}"
    await service.update(cb)
    clock.advance()
    return cb


def test_default_off_and_configuration(monkeypatch):
    monkeypatch.delenv("WOKKER_INVOICE_OCR_ENABLED", raising=False)
    assert Config.from_env({"BOT_TOKEN": TOKEN}) is None
    app = web.Application()
    assert install(app) is False
    assert not list(app.router.routes())
    assert not list(create_app().router.routes())
    env = {"WOKKER_INVOICE_OCR_ENABLED": "1", "WOKKER_INVOICE_OCR_INBOUND": "verified_webhook",
           "WOKKER_INVOICE_OCR_OWNER_ID": str(OWNER), "BOT_TOKEN": TOKEN,
           "WOKKER_INVOICE_OCR_WEBHOOK_SECRET": WEBHOOK, "WOKKER_INVOICE_OCR_WORKER_TOKEN": WORKER}
    assert Config.from_env(env) == CONFIG
    for changes in ({"BOT_TOKEN": "invalid"}, {"WOKKER_INVOICE_OCR_OWNER_ID": "0"},
                    {"TELEGRAM_REMINDERS_OWNER_ID": "999"},
                    {"WOKKER_INVOICE_OCR_WORKER_TOKEN": WEBHOOK},
                    {"WOKKER_INVOICE_OCR_WEBHOOK_SECRET": "short"},
                    {"WOKKER_INVOICE_OCR_INBOUND": "unverified"}):
        assert Config.from_env({**env, **changes}) is None


def test_real_https_owner_entry_and_worker_contract(tmp_path):
    cert, key = tmp_path / "synthetic.pem", tmp_path / "synthetic-key.pem"
    subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048",
                    "-keyout", str(key), "-out", str(cert), "-days", "1",
                    "-subj", "/CN=localhost"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ssl_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_context.load_cert_chain(cert, key)

    async def scenario():
        clock, bot = Clock(), FakeBot()
        service = InvoiceOCR(CONFIG, bot, clock)
        app = web.Application()
        app[KEY] = service
        app.add_routes(ROUTES)
        server = TestServer(app)
        await server.start_server(ssl=ssl_context)
        async with TestClient(server, connector=aiohttp.TCPConnector(ssl=False)) as client:
            owner_header = {"X-Telegram-Bot-Api-Secret-Token": WEBHOOK}
            worker_header = {"Authorization": "Bearer " + WORKER}

            async def post(path, payload, headers=None, status=200):
                r = await client.post(PREFIX + path, json=payload, headers=headers or {})
                assert r.status == status
                assert r.headers["Cache-Control"] == "no-store"
                return await r.json()

            clock.advance()
            await post("/telegram", msg(clock, 1, text="/start"), status=403)
            await post("/poll", {}, owner_header, status=403)
            await post("/telegram", msg(clock, 1, text="/start", chat={"type":"group","id":OWNER}), owner_header)
            await post("/telegram", msg(clock, 1, text="/start", **{"from":{"id":999,"is_bot":False}}), owner_header)
            await post("/telegram", msg(clock, 1, text="/start invalid_nonce"), owner_header)
            assert not bot.sent
            await post("/telegram", msg(clock, 1, text="/start"), owner_header)
            assert bot.sent[-1][1]
            nonce = bot.sent[-1][1]
            await post("/telegram", msg(clock, 1, text="/start"), owner_header)
            assert len(bot.sent) == 1
            clock.advance()
            forged = callback(clock, bot, "ocr:" + "0"*32)
            await post("/telegram", forged, owner_header)
            await post("/telegram", callback(clock, bot, "ocr:" + nonce, **{"from":{"id":999,"is_bot":False}}), owner_header)
            assert not bot.callbacks
            valid = callback(clock, bot, "ocr:" + nonce)
            await post("/telegram", valid, owner_header)
            await post("/telegram", valid, owner_header)
            assert len(bot.callbacks) == 1
            clock.advance()
            await post("/telegram", photo(clock, bot, 2, forward_origin={"type":"user"}), owner_header)
            assert not bot.downloads
            update = photo(clock, bot, 3)
            await post("/telegram", update, owner_header)
            await post("/telegram", update, owner_header)
            assert len(bot.downloads) == 1
            job = (await post("/poll", {}, worker_header))["job"]
            assert set(job) == {"id", "lease", "expires_in", "mime", "image_b64"}
            assert job["expires_in"] == 120 and job["mime"] == "image/png"
            cleaned = base64.b64decode(job["image_b64"], validate=True)
            assert cleaned == canonical_photo(bot.image, bot.mime)[1]
            assert valid_image(cleaned, "image/png")
            assert await post("/poll", {}, worker_header) == {"job": None}
            envelope = {"id": job["id"], "lease": job["lease"], "result": RESULT}
            await post("/ack", envelope, status=403)
            await post("/ack", {**envelope, "lease":"0"*32}, worker_header, status=409)
            await post("/ack", {**envelope,"result":{**RESULT,"amount":"-1"}}, worker_header, status=400)
            assert (await post("/ack", envelope, worker_header)) == {"accepted": True}
            before = len(bot.sent)
            assert (await post("/ack", envelope, worker_header)) == {"accepted": True}
            await post("/ack", {**envelope,"result":{**RESULT,"amount":"241"}}, worker_header, status=409)
            assert len(bot.sent) == before
            assert "DEMO-0008" in bot.sent[-1][0] and "240.00" in bot.sent[-1][0]
            assert service.job is None
            assert all("DEMO-0008" not in repr(x) for x in service.receipts.values())
            assert await post("/poll", {}, worker_header) == {"job": None}
            service.close()
    asyncio.run(scenario())


def test_retry_limit_timeout_and_restart_fail_closed():
    async def scenario():
        clock, bot = Clock(), FakeBot()
        service = InvoiceOCR(CONFIG, bot, clock)
        stale_callback = await select(service, clock, bot)
        old = photo(clock, bot)
        await service.update(old)
        first = (await service.poll())["job"]
        assert first
        clock.advance(121)
        second = (await service.poll())["job"]
        assert second["id"] == first["id"] and second["lease"] != first["lease"]
        assert not await service.ack(first["id"], first["lease"], RESULT)
        assert await service.fail(second["id"], second["lease"], True)
        assert await service.poll() == {"job": None}
        assert service.job is None and "не завершилось" in bot.sent[-1][0]
        # An authorized fresh scan can be completed despite an uncertain
        # Telegram send; acknowledgement never triggers a second send.
        await select(service, clock, bot, 4)
        await service.update(photo(clock, bot, 5))
        job = (await service.poll())["job"]
        bot.fail_send = True
        assert await service.ack(job["id"], job["lease"], RESULT)
        attempts = len(bot.sent)
        assert await service.ack(job["id"], job["lease"], RESULT)
        assert len(bot.sent) == attempts
        bot.fail_send = False
        service.close()
        clock.advance(1)
        restarted = InvoiceOCR(CONFIG, bot, clock)
        await restarted.update(old)
        await restarted.update(stale_callback)
        assert not await restarted.ack(job["id"], job["lease"], RESULT)
        assert restarted.job is None
        before = len(bot.downloads)
        await select(restarted, clock, bot, 6)
        await restarted.update(old)  # old message cannot enter new mode
        assert len(bot.downloads) == before
        await restarted.update(photo(clock, bot, 7))
        clock.advance(301)
        assert await restarted.poll() == {"job": None}
        assert restarted.job is None and restarted.timeout_notice
    asyncio.run(scenario())


@pytest.mark.parametrize("change", [{"status":"other"}, {"status":"ok","number":None},
                                   {"status":"failed"}, {"date":"2026-02-31"}, {"item_count":True},
                                   {"amount":"1e8"}, {"supplier":"x\n"}, {"number":"x"*81}])
def test_bad_result(change):
    with pytest.raises(ValueError):
        normalize_result({**RESULT, **change})


def test_canonical_photo_drops_metadata_and_preserves_oriented_pixels():
    buf = BytesIO()
    original = Image.new("RGB", (12, 8), "white")
    original.getexif()[274] = 6
    original.getexif()[270] = "synthetic metadata"
    original.save(buf, "JPEG", exif=original.getexif())
    mime, data = canonical_photo(buf.getvalue(), "image/jpeg")
    assert mime == "image/png"
    with Image.open(BytesIO(data), formats=("PNG",)) as clean:
        assert clean.size == (8, 12) and clean.mode == "RGB"
        assert not clean.getexif() and "synthetic metadata" not in repr(clean.info)
    with pytest.raises(TransportError):
        canonical_photo(raster("GIF"), "image/png")


def test_valid_formats_and_partial_results():
    assert valid_image(raster(), "image/jpeg")
    assert valid_image(raster("PNG"), "image/png")
    assert not valid_image(raster("GIF"), "image/png")
    assert not valid_image(raster(), "image/png")
    assert not valid_image(raster(size=(5001, 1)), "image/jpeg")
    assert normalize_result({**RESULT,"status":"needs_review","supplier":None})["supplier"] is None
    assert normalize_result({k: ("failed" if k == "status" else None) for k in RESULT})["status"] == "failed"

def test_bot_verification_and_file_download_allowlist():
    class Response:
        def __init__(self, value=None, raw=None, mime="application/json", status=200):
            self.raw = raw if raw is not None else json.dumps(value).encode()
            self.content_type, self.status = mime, status
            self.content = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def iter_chunked(self, size):
            yield self.raw

    class Session:
        def __init__(self, image):
            self.image = image
            self.identity = {"id":BOT,"is_bot":True,"username":"Wok_kerbot"}
            self.path = "photos/file_test.jpg"
            self.calls = []
            self.mime = "image/jpeg"

        def post(self, url, json, allow_redirects):
            assert allow_redirects is False
            assert url.startswith("https://api.telegram.org/bot" + TOKEN + "/")
            method = url.rsplit("/", 1)[-1]
            self.calls.append(method)
            value = self.identity if method == "getMe" else {"file_path":self.path,"file_size":len(self.image)}
            return Response({"ok":True,"result":value})

        def get(self, url, allow_redirects):
            assert allow_redirects is False
            assert url == "https://api.telegram.org/file/bot" + TOKEN + "/" + self.path
            self.calls.append("download")
            return Response(raw=self.image,mime=self.mime)

    async def scenario():
        image = raster()
        cand = {"file_id":"test_file","file_size":len(image),"width":12,"height":12}
        session = Session(image)
        session.identity = {**session.identity, "username":"other"}
        with pytest.raises(TransportError):
            await Telegram(CONFIG, session).photo(cand)
        assert session.calls == ["getMe"]
        session.identity["username"] = "Wok_kerbot"
        transport = Telegram(CONFIG, session)
        session.path = "../private/file_test.jpg"
        with pytest.raises(TransportError):
            await transport.photo(cand)
        assert "download" not in session.calls
        session.path = "photos/file_test.jpg"
        session.mime = "text/html"
        with pytest.raises(TransportError):
            await transport.photo(cand)
        session.mime = "image/jpeg"
        assert await transport.photo(cand) == ("image/jpeg", image)
    asyncio.run(scenario())
