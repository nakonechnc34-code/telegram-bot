import socket
import struct
import threading

import pytest

from utils.medical_antivirus import scan_payload


@pytest.mark.parametrize("reply,expected",[
    (b"stream: OK\0","clean"),
    (b"stream: Fixture FOUND\0","blocked"),
    (b"stream: scan limit ERROR\0","unavailable"),
    (b"stream: OK","unavailable"),
    (b"unexpected OK\0","unavailable"),
    (b"","unavailable"),
])
def test_local_scanner_protocol(tmp_path,monkeypatch,reply,expected):
    path=str(tmp_path/"clamd.sock")
    monkeypatch.setenv("MEDICAL_CLAMD_SOCKET",path)
    payload=b"%PDF-fixture"*7000
    received=[]
    def exact(client,n):
        data=bytearray()
        while len(data)<n:
            part=client.recv(n-len(data))
            if not part:
                raise EOFError()
            data.extend(part)
        return bytes(data)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as server:
        server.bind(path)
        server.listen(1)
        server.settimeout(3)
        def run():
            with server.accept()[0] as client:
                client.settimeout(3)
                received.append(exact(client,10))
                while True:
                    length=struct.unpack("!I",exact(client,4))[0]
                    if not length:
                        break
                    received.append(exact(client,length))
                if reply:
                    client.sendall(reply)
        worker=threading.Thread(target=run,daemon=True)
        worker.start()
        assert scan_payload(payload)==expected
        worker.join(timeout=3)
    assert not worker.is_alive()
    assert received[0]==b"zINSTREAM\0"
    assert b"".join(received[1:])==payload


def test_missing_scanner_fails_closed(monkeypatch,tmp_path):
    monkeypatch.delenv("MEDICAL_CLAMD_SOCKET",raising=False)
    assert scan_payload(b"fixture")=="unavailable"
    monkeypatch.setenv("MEDICAL_CLAMD_SOCKET",str(tmp_path/"missing.sock"))
    assert scan_payload(b"fixture")=="unavailable"
