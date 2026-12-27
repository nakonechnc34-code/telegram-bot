"""Isolated subprocess TLS service, synthetic Telegram transport and worker."""
import asyncio
import base64
import json
import multiprocessing
import os
import socket
import ssl
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, ProxyHandler, HTTPSHandler, build_opener

from aiohttp import web
import pytest

from routes.telegram_invoice_ocr import PREFIX, install
from scripts.run_invoice_ocr import classify_webhook, expected_url, serve, singleton, tls_context
from tests.test_telegram_invoice_ocr import (
    CONFIG, OWNER, BOT, TOKEN, WEBHOOK, WORKER, RESULT, FakeBot, raster,
)


def config_env():
    return {
        "WOKKER_INVOICE_OCR_ENABLED": "1",
        "WOKKER_INVOICE_OCR_INBOUND": "verified_webhook",
        "WOKKER_INVOICE_OCR_OWNER_ID": str(OWNER),
        "BOT_TOKEN": TOKEN,
        "WOKKER_INVOICE_OCR_WEBHOOK_SECRET": WEBHOOK,
        "WOKKER_INVOICE_OCR_WORKER_TOKEN": WORKER,
    }


def _child(cert, key, channel):
    os.environ.update(config_env())
    os.environ.pop("TELEGRAM_REMINDERS_OWNER_ID", None)
    # This is injected only in the synthetic child, not selectable by CLI.
    class Bot(FakeBot):
        async def send(self, body, nonce=None):
            n = await super().send(body, nonce)
            channel.send((body, nonce))
            return n

    app = web.Application(client_max_size=65536)
    install(app, telegram_factory=lambda config, session: Bot())
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    channel.send(sock.getsockname()[1])
    serve(app, tls_context(cert, key), sock=sock)


def test_cli_default_off():
    env = {**os.environ, "WOKKER_INVOICE_OCR_ENABLED": "0"}
    proc = subprocess.run([sys.executable, "-m", "scripts.run_invoice_ocr"],
                          env=env, capture_output=True, timeout=15, text=True)
    assert proc.returncode == 0
    assert proc.stdout.strip() == "invoice OCR is OFF; no listener"
    assert not proc.stderr


def test_preflight_sanitization_and_exclusivity(tmp_path):
    url = "https://ocr.example.test:8443" + PREFIX + "/telegram"
    assert expected_url({"WOKKER_INVOICE_OCR_EXPECTED_WEBHOOK": url}) == url
    for bad in (url + "?secret=abc", url.replace("https", "http"),
                url.replace(":8443", ":27017"), url.replace("ocr.", "user@ocr.")):
        with pytest.raises(ValueError):
            expected_url({"WOKKER_INVOICE_OCR_EXPECTED_WEBHOOK": bad})
    info = classify_webhook({"url":"https://private.example.test/secret",
                             "pending_update_count":2,"last_error_message":"private"}, url)
    assert info == {"webhook":"different","pending_updates":2,
                    "recent_delivery_error_reported":False,"exclusive_ingress_proved":False}
    assert classify_webhook({"url":"","pending_update_count":0}, url)["exclusive_ingress_proved"] is False
    lockdir = tmp_path / "lock"
    lockdir.mkdir(mode=0o700)
    path = str(lockdir / "instance.lock")
    with singleton(path):
        with pytest.raises(BlockingIOError):
            with singleton(path):
                pytest.fail("second service started")
    with singleton(path):
        pass


def test_cross_process_synthetic_webhook_worker(tmp_path):
    cert, key = str(tmp_path / "cert.pem"), str(tmp_path / "key.pem")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", key, "-out", cert, "-days", "1",
                    "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, capture_output=True, timeout=20)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=_child, args=(cert, key, child))
    proc.start()
    try:
        assert parent.poll(15)
        port = parent.recv()
        ssl_ctx = ssl.create_default_context(cafile=cert)
        client = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl_ctx))
        headers = {"Content-Type":"application/json"}
        tg = {**headers, "X-Telegram-Bot-Api-Secret-Token":WEBHOOK}
        worker = {**headers, "Authorization":"Bearer " + WORKER}

        def request(path, body, hdr):
            url = f"https://127.0.0.1:{port}" + PREFIX + path
            req = Request(url, json.dumps(body).encode(), hdr, method="POST")
            try:
                with client.open(req, timeout=3) as response:
                    return response.status, json.loads(response.read())
            except HTTPError as exc:
                return exc.code, json.loads(exc.read())

        deadline = time.monotonic() + 10
        while True:
            try:
                assert request("/poll", {}, worker) == (200, {"job":None})
                break
            except (OSError, URLError):
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)

        # Real boot/mode temporal guards, no fake clock here.
        time.sleep(1.1)
        def msg(mid, **extra):
            return {"update_id":mid,"message":{"message_id":mid,"date":int(time.time()),
                    "chat":{"type":"private","id":OWNER},"from":{"id":OWNER,"is_bot":False}, **extra}}
        assert request("/telegram", msg(1, text="/invoice_ocr"), headers)[0] == 403
        assert request("/telegram", msg(2, text="/invoice_ocr"), tg)[0] == 200
        assert parent.poll(5)
        _, nonce = parent.recv()
        assert nonce
        time.sleep(1.1)
        cb = {"update_id":3,"callback_query":{"id":"fixture_callback",
              "from":{"id":OWNER,"is_bot":False},"data":"ocr:"+nonce,
              "message":{"message_id":1,"date":int(time.time()),
                         "chat":{"type":"private","id":OWNER},"from":{"id":BOT,"is_bot":True}}}}
        assert request("/telegram", cb, tg)[0] == 200
        assert parent.poll(5)
        parent.recv()  # one-photo instruction, not OCR output
        time.sleep(1.1)
        photo = msg(4, photo=[{"file_id":"fixture_photo","width":12,"height":12,
                              "file_size":len(raster())}])
        assert request("/telegram", photo, tg)[0] == 200
        assert parent.poll(5)
        assert "Фото принято" in parent.recv()[0]
        assert request("/poll", {}, headers)[0] == 403
        status, response = request("/poll", {}, worker)
        assert status == 200 and response["job"]
        job = response["job"]
        assert job["mime"] == "image/png"
        assert base64.b64decode(job["image_b64"]).startswith(b"\x89PNG")
        ack = {"id":job["id"],"lease":job["lease"],"result":RESULT}
        assert request("/ack", ack, worker) == (200, {"accepted":True})
        assert parent.poll(5)
        text, nonce = parent.recv()
        assert "DEMO-0008" in text and "240.00" in text and nonce is None
        assert request("/ack", ack, worker) == (200, {"accepted":True})
        assert not parent.poll(0.2)
        assert request("/poll", {}, worker) == (200, {"job":None})
    finally:
        proc.terminate()
        proc.join(10)
        if proc.is_alive():
            proc.kill()
            proc.join(5)
        parent.close()
        child.close()

def test_read_only_preflight_uses_no_update_or_registration(monkeypatch):
    from scripts import run_invoice_ocr
    calls = []
    class Transport:
        def __init__(self, config, session):
            assert config.owner == OWNER
        async def verify(self):
            calls.append("getMe")
        async def call(self, method):
            calls.append(method)
            return {"url":"","pending_update_count":0}
    monkeypatch.setattr(run_invoice_ocr, "Telegram", Transport)
    env = {**config_env(), "WOKKER_INVOICE_OCR_ENABLED":"0",
           "WOKKER_INVOICE_OCR_EXPECTED_WEBHOOK":"https://ocr.example.test" + PREFIX + "/telegram"}
    assert asyncio.run(run_invoice_ocr.preflight(env))["webhook"] == "absent"
    assert calls == ["getMe", "getWebhookInfo"]
