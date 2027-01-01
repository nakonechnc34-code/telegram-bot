"""Preparation host only. Fetch exactly the selected official, hash-locked #963 wheel(s)."""
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

LOCK="0e546b0585e32f258f41b96f9b0ea7df88150c1aecdc57dfa328d921be139f38"
HERE=Path(__file__).resolve().parent

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None

def main():
    if len(sys.argv)!=3 or sys.argv[1] not in ("all","attrs"):
        raise SystemExit("fetch_wheels.py all|attrs NEW_PRIVATE_DIR")
    raw=(HERE/"wheels.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=LOCK:raise SystemExit("HOLD wheel catalog")
    rows=json.loads(raw);root=Path(sys.argv[2]);root.mkdir(mode=0o700)
    for row in rows:
        if sys.argv[1]!="all" and row["name"]!=sys.argv[1]:continue
        url=row["url"]
        if not url.startswith("https://files.pythonhosted.org/"):raise SystemExit("HOLD wheel URL")
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        with opener.open(url,timeout=60) as f:
            if f.status!=200 or f.geturl()!=url:raise SystemExit("HOLD wheel origin")
            data=f.read(row["size"]+1)
        if len(data)!=row["size"] or hashlib.sha256(data).hexdigest()!=row["sha256"]:raise SystemExit("HOLD wheel hash")
        p=root/row["filename"]
        with p.open("xb") as f:f.write(data)
        p.chmod(0o400)
    print("PINNED_WHEELS_STAGED_ONLY",sys.argv[1])
if __name__=="__main__":main()
