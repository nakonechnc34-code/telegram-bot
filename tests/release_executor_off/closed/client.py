"""One GET in the disconnected fixture. Only the receiver can read its mTLS key."""
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys


def fetch(resource):
    root = Path(__file__).resolve().parent
    if not (sys.flags.isolated and os.geteuid() == os.getegid() == 65533 and not os.getgroups()
            and {n for _, n in socket.if_nameindex()} == {"lo"}
            and not os.access("/var/run/docker.sock", os.W_OK)
            and not any(os.access(root.parent / d, os.X_OK) for d in ("private", "signing", "origin", "inbox"))
            and re.fullmatch(r"offer|revocations|sha256/[a-f0-9]{64}", resource)):
        raise SystemExit("OFF")
    port = json.loads((root / "endpoint.json").read_bytes())["port"]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(root / "ca.crt")
    ctx.load_cert_chain(root / "reader.crt", root / "reader.key")
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=5)
    try:
        conn.request("GET", "/orders/" + resource, headers={"Accept-Encoding": "identity"})
        with conn.getresponse() as r:
            sizes = r.headers.get_all("Content-Length", [])
            limit = 2**30 if resource.startswith("sha256/") else 256 * 1024
            if (r.status != 200 or r.getheader("Transfer-Encoding") is not None
                    or r.getheader("Content-Encoding") is not None or len(sizes) != 1
                    or not sizes[0].isdigit() or not 0 < int(sizes[0]) <= limit):
                raise ValueError()
            remaining = int(sizes[0])
            while remaining:
                chunk = r.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise EOFError()
                sys.stdout.buffer.write(chunk)
                remaining -= len(chunk)
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        fetch(sys.argv[1])
    except (OSError, EOFError, ValueError, http.client.HTTPException):
        raise SystemExit(75) from None
