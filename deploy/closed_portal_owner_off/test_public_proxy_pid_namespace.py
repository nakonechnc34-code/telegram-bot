#!/usr/bin/env python3
"""Actual Docker private PID namespace vs host Unix peer UID; fixture only."""
import os
import socket
import struct
import sys
import types
from pathlib import Path
sys.path.insert(0,"/fixture")
from public_proxy_guard_off import native_peer
p=Path("/fixture/peer.sock")
with socket.socket(socket.AF_UNIX) as server:
    server.bind(str(p));p.chmod(0o666);server.listen(1)
    for expected in (True,False):
        conn,_=server.accept()
        with conn:
            peer_pid,peer_uid,peer_gid=struct.unpack("3i",conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            assert peer_pid==0, "test requires host peer outside container PID namespace"
            assert peer_uid==(19002 if expected else 19003)
            assert peer_gid==peer_uid
            req=types.SimpleNamespace(transport=types.SimpleNamespace(get_extra_info=lambda key:conn))
            assert native_peer(req,19002) is expected
            conn.sendall(b"OK")
print("ACTUAL_HOST_UID_VALID_PRIVATE_PID_ZERO_WRONG_UID_DENIED")
