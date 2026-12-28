"""Offline-only response classification; no source, provider or delivery calls."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as peer
from utils import vendor_order_alert_sender as sender


@pytest.mark.parametrize("response,detail",[
    (b"HTTP/1.1 403 Forbidden\r\n\r\n","http_403"),
    (b"HTTP/1.1 404 Not Found\r\n\r\n","http_404"),
    (b"HTTP/1.0 409 Private synthetic reason\r\n\r\n","http_409"),
    (b"HTTP/1.1 502 Bad Gateway\r\n\r\n","http_other_status"),
    (b"HTTP/9.9 secret synthetic status\r\n\r\n","status_line"),
    (b"HTTP/1.1 200 OK\r\nprivate malformed\r\n\r\n","header_syntax"),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\ncontent-length: 2\r\n\r\n","duplicate_header"),
    (b"HTTP/1.1 200 OK\r\nContent-Type: text/private\r\nContent-Length: 2\r\n\r\n{}","content_type"),
    (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\nContent-Length: 2\r\n\r\n{}","transfer_encoding"),
    (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: +2\r\n\r\n{}","length_syntax"),
    (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 3\r\n\r\n{}x","length_cap"),
    (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}x","trailing_body"),
])
def test_exact_existing_exchange_rejects_with_fixed_detail(monkeypatch,response,detail):
    async def run():
        reader=asyncio.StreamReader()
        reader.feed_data(response);reader.feed_eof()
        writer=Mock();writer.drain=AsyncMock()
        open_connection=AsyncMock(return_value=(reader,writer))
        monkeypatch.setattr(peer.asyncio,"open_connection",open_connection)
        with pytest.raises(wire.PullError,match="^invalid_response$") as caught:
            await peer._exchange("synthetic.invalid",8443,None,"GET","/synthetic",max_body=2)
        assert peer.response_detail(caught.value)==detail
        assert "private" not in repr(caught.value).lower()
        open_connection.assert_awaited_once()
        writer.close.assert_called_once()
    asyncio.run(run())


def test_valid_response_unchanged(monkeypatch):
    async def run():
        reader=asyncio.StreamReader()
        reader.feed_data(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}")
        reader.feed_eof()
        writer=Mock();writer.drain=AsyncMock()
        monkeypatch.setattr(peer.asyncio,"open_connection",AsyncMock(return_value=(reader,writer)))
        assert await peer._exchange("synthetic.invalid",8443,None,"GET","/synthetic",max_body=2)==b"{}"
    asyncio.run(run())


@pytest.mark.parametrize("enabled",[False,True])
@pytest.mark.parametrize("stage",["pre_claim","post_claim"])
def test_proof_trace_off_and_fixed_stage_no_extra_io(monkeypatch,caplog,enabled,stage):
    error=peer._invalid_response("http_409")
    mock=AsyncMock(side_effect=error)
    monkeypatch.setattr(sender.peer,"_exchange",mock)
    monkeypatch.delenv(sender.PREFIX+"PROOF_HTTP_DIAG",raising=False)
    if enabled:monkeypatch.setenv(sender.PREFIX+"PROOF_HTTP_DIAG","1")
    initial=(SimpleNamespace(address="synthetic.invalid"),1)
    with pytest.raises(wire.PullError,match="^invalid_response$"):
        asyncio.run(sender._proof_exchange(initial,None,stage))
    mock.assert_awaited_once_with("synthetic.invalid",sender.peer.PORT,None,"GET",sender.proof.PATH)
    marker=f"Vendor proof exchange diagnostic: stage={stage} response=http_409"
    assert (marker in caplog.text)==enabled
    assert "synthetic.invalid" not in caplog.text


def test_foreign_detail_not_emitted(monkeypatch,caplog):
    error=wire.PullError("invalid_response");error.response_detail="private synthetic value"
    monkeypatch.setattr(sender.peer,"_exchange",AsyncMock(side_effect=error))
    monkeypatch.setenv(sender.PREFIX+"PROOF_HTTP_DIAG","1")
    with pytest.raises(wire.PullError):
        asyncio.run(sender._proof_exchange((SimpleNamespace(address="synthetic.invalid"),1),None,"pre_claim"))
    assert "response=unknown" in caplog.text
    assert "private synthetic value" not in caplog.text

@pytest.mark.parametrize("stage",["pre_claim","post_claim"])
def test_drain_stops_without_delivery_on_exact_proof_failure(monkeypatch,caplog,stage):
    error=peer._invalid_response("http_409")
    mock=AsyncMock(side_effect=[error] if stage=="pre_claim" else [b"{}",error])
    claim=Mock(return_value=object())
    deliver=Mock()
    monkeypatch.setattr(sender.peer,"_exchange",mock)
    monkeypatch.setattr(sender,"authorized",Mock(return_value=True))
    monkeypatch.setattr(sender,"validate_proofs",Mock(return_value={}))
    monkeypatch.setattr(sender,"claim_one",claim)
    monkeypatch.setattr(sender,"deliver",deliver)
    monkeypatch.setenv(sender.PREFIX+"PROOF_HTTP_DIAG","1")
    initial=(SimpleNamespace(address="synthetic.invalid"),1)
    with pytest.raises(wire.PullError,match="^invalid_response$"):
        asyncio.run(sender.drain(initial,None,None,b"{}",None,lambda:None))
    assert mock.await_count==(1 if stage=="pre_claim" else 2)
    assert claim.call_count==(0 if stage=="pre_claim" else 1)
    deliver.assert_not_called()
    assert f"stage={stage} response=http_409" in caplog.text
