"""Check the service itself and the assigned database role, independently of other modules."""
from http.client import HTTPSConnection
import os
from pathlib import Path
import socket
import ssl
import struct
from services import connect


def https():
    ctx = ssl.create_default_context(cafile="/keys/tls.crt")
    return HTTPSConnection("127.0.0.1", 8443, context=ctx, timeout=4)


def check():
    uid = os.getuid()
    if uid == 10003:
        conn = https()
        conn.request("GET", "/api/health", headers={"Host": "wokkeruser.ru"})
        if conn.getresponse().status != 200:
            raise SystemExit(1)
        return
    if uid == 10001:
        if not Path("/tmp/ready").is_file():
            raise SystemExit(1)
        sql = """SELECT count(*)=1 FROM wokker_iiko_kernel_lab.plan p
                 JOIN wokker_iiko_kernel_lab.account a USING(account,revision)
                 WHERE p.restaurant='f01' AND p.state='published' AND NOT a.held AND a.active AND p.active"""
    elif uid == 10002:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(2)
            sock.connect("/reader/sales.sock")
            if struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != uid:
                raise SystemExit(1)
        sql = """SELECT count(DISTINCT restaurant)=18 FROM wokker_iiko_kernel_lab.sales_current
                 JOIN fixture_pin USING(account,revision,restaurant,mapping,business_day,generation,digest,observed_at)
                 WHERE business_day=current_date AND freshness='fresh'"""
    else:
        raise SystemExit(1)
    with connect("iiko" if uid == 10001 else "sales") as conn, conn.cursor() as cur:
        cur.execute(sql)
        if cur.fetchone() != (True,):
            raise SystemExit(1)


if __name__ == "__main__":
    check()
