"""PREPARATION HOST ONLY. Fetch public source at exact revisions; no tokens, login, proxy forwarding or redirects."""
import concurrent.futures
import importlib.util
import os
from pathlib import Path
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("stage", HERE / "stage.py")
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fill(cache):
    cache.mkdir(mode=0o700)
    def one(row):
        url = "https://raw.githubusercontent.com/nakonechnc34-code/telegram-bot/" + row["revision"] + "/" + row["path"]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(url, timeout=30) as reply:
            stage.require(reply.geturl() == url and reply.status == 200, "source HTTP")
            data = reply.read(row["bytes"] + 1)
        stage.require(len(data) == row["bytes"] and stage.digest(data) == row["sha256"], "source mismatch: " + row["path"])
        f = cache / row["revision"] / row["path"]
        f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with f.open("xb") as dst:
            dst.write(data)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(one, stage.lock()["sources"]))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: fetch_public_sources.py NEW_CACHE (CI/preparation machine only)")
    fill(Path(sys.argv[1]))
