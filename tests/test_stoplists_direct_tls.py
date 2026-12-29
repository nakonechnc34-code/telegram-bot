"""Synthetic only: no DNS or live socket in these tests."""
import asyncio
import errno
import socket
import ssl
import struct
from types import SimpleNamespace
import pytest
from utils import iiko_direct_tls_probe as probe,iiko_supabase_ca as ca


@pytest.fixture
def pins(monkeypatch):
    project="abcdefghijklmnopqrst"
    host="db."+project+".supabase.co"
    for name in probe._OFF_FLAGS:monkeypatch.setenv(name,"0")
    monkeypatch.delenv("WOKKER_IIKO_GATE_PROVISION_ONCE",raising=False)
    monkeypatch.setenv(probe.FLAG,"1")
    monkeypatch.setenv(probe.PROJECT_ENV,project)
    monkeypatch.setenv(probe.HOST_ENV,host)
    monkeypatch.setenv(ca.FILE_ENV,ca.BUNDLE_SELECTOR)
    monkeypatch.setenv(ca.HASH_ENV,ca.BUNDLE_SHA256)
    return host


V6=(socket.AF_INET6,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("2606:4700:4700::1111",5432,0,0))
V4=(socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("8.8.8.8",5432))


def test_direct_address_choice_only_public_one_no_fallback():
    assert probe._choose_public([V4,V6])==(socket.AF_INET6,V6[-1])
    assert probe._choose_public([V4])==(socket.AF_INET,V4[-1])
    bad=[(socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("127.0.0.1",5432)),
         (socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("224.0.0.1",5432)),
         (socket.AF_INET6,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("::ffff:8.8.8.8",5432,0,0)),
         (socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,"",("8.8.8.8",80))]
    assert probe._choose_public(bad) is None


def test_direct_probe_off_wrong_pin_ca_dns_and_single_address(pins,monkeypatch):
    calls=[]
    async def resolve(host):
        calls.append(("dns",host))
        return [V4,V6]
    async def exchange(family,addr,host,context,result):
        calls.append(("exchange",family,addr))
        assert context.check_hostname and context.verify_mode==ssl.CERT_REQUIRED
        assert context.minimum_version==ssl.TLSVersion.TLSv1_2
        return probe._finish(result,"network_unavailable")
    monkeypatch.setattr(probe,"_resolve",resolve)
    monkeypatch.setattr(probe,"_exchange",exchange)
    monkeypatch.setenv(probe.FLAG,"0")
    assert asyncio.run(probe.direct_tls_probe())["reason"]=="disabled"
    monkeypatch.setenv(probe.FLAG,"1")
    monkeypatch.setenv(probe.HOST_ENV,"db.evil.example")
    assert asyncio.run(probe.direct_tls_probe())["reason"]=="pins_unqualified"
    monkeypatch.setenv(probe.HOST_ENV,pins)
    monkeypatch.setenv(ca.HASH_ENV,"a"*64)
    assert asyncio.run(probe.direct_tls_probe())["reason"]=="ca_unqualified"
    assert not calls
    monkeypatch.setenv(ca.HASH_ENV,ca.BUNDLE_SHA256)
    result=asyncio.run(probe.direct_tls_probe())
    assert result["reason"]=="network_unavailable" and result["address_family"]=="ipv6"
    assert calls==[("dns",pins),("exchange",socket.AF_INET6,V6[-1])]
    assert result["credentials_sent"] is False and result["database_queries"]==result["provider_calls"]==0
    assert pins not in str(result) and V6[-1][0] not in str(result)
    monkeypatch.setenv("WOKKER_IIKO_SHARED_ADMISSION_ENABLED","1")
    assert asyncio.run(probe.direct_tls_probe())["reason"]=="flags_not_off"
    assert len(calls)==2


class FakeSocket:
    def __init__(self):self.closed=False
    def setblocking(self,value):assert value is False
    def close(self):self.closed=True

class FakeLoop:
    def __init__(self,reply=b"S",error=None):
        self.reply,self.error=reply,error
        self.sent=[]
    async def sock_connect(self,sock,addr):
        if self.error:raise self.error
    async def sock_sendall(self,sock,data):self.sent.append(data)
    async def sock_recv(self,sock,size):
        assert size==1
        return self.reply

class FakeWriter:
    def __init__(self):self.closed=False
    def get_extra_info(self,name):
        assert name=="ssl_object"
        return SimpleNamespace(version=lambda:"TLSv1.3")
    def close(self):self.closed=True
    async def wait_closed(self):pass


def test_exact_sslrequest_no_startup_or_credentials(pins):
    sock=FakeSocket();loop=FakeLoop();writer=FakeWriter();calls=[]
    async def open_stream(**kwargs):
        calls.append(kwargs)
        return None,writer
    ctx=ssl.create_default_context(cafile=ca.validated_path())
    result=asyncio.run(probe._exchange(socket.AF_INET6,V6[-1],pins,ctx,probe._blank(),
        loop=loop,socket_factory=lambda *a:sock,open_stream=open_stream))
    assert loop.sent==[struct.pack("!II",8,80877103)]
    assert len(calls)==1 and calls[0]["server_hostname"]==pins and writer.closed
    assert result["reason"]=="tls_verified" and result["tls_verified"]
    assert result["credentials_sent"] is False and result["database_queries"]==0


def test_sslrequest_refusal_network_and_certificate_fail_closed(pins):
    ctx=ssl.create_default_context(cafile=ca.validated_path())
    for loop,expected in ((FakeLoop(error=OSError(errno.ENETUNREACH,"synthetic")),"network_unavailable"),
                          (FakeLoop(reply=b"N"),"server_tls_refused"),
                          (FakeLoop(reply=b"E"),"ssl_negotiation_unqualified")):
        sock=FakeSocket()
        async def should_not_open(**kw):raise AssertionError("TLS not authorized")
        r=asyncio.run(probe._exchange(socket.AF_INET6,V6[-1],pins,ctx,probe._blank(),
            loop=loop,socket_factory=lambda *a:sock,open_stream=should_not_open))
        assert r["reason"]==expected and not r["tls_verified"] and sock.closed
        assert r["credentials_sent"] is False and r["database_queries"]==0
    sock=FakeSocket();loop=FakeLoop()
    async def bad_certificate(**kw):raise ssl.SSLCertVerificationError("private synthetic cert error")
    r=asyncio.run(probe._exchange(socket.AF_INET6,V6[-1],pins,ctx,probe._blank(),
        loop=loop,socket_factory=lambda *a:sock,open_stream=bad_certificate))
    assert r["reason"]=="certificate_unverified" and not r["tls_verified"] and sock.closed
    assert "private" not in str(r)
