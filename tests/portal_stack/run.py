"""A single disposable Compose run, bounded to the synthetic profile."""
from collections import Counter
import json
import math
import os
from pathlib import Path
import tempfile
import threading
import time
import sys

from stage import kit, stage, HERE

BASE = kit.HERE / "compose.yml"


class Stack(kit.Kit):
    def compose(self, *args, **kw):
        env = {**os.environ, "SECRETS": str(self.keys),
               **{k.upper()+"_IMAGE": v for k,v in self.config["images"].items()}}
        return kit.run(*self.docker, "compose", "--env-file", "/dev/null", "-f", BASE,
                       "-f", HERE / "compose.yml", "-p", self.config["project"],
                       "--profile", "synthetic", *args, env=env, **kw)

    def build(self):
        # Distinct immutable images. The first release reads through the
        # private service without reuse, the second enables the bounded cache.
        def context(directory):
            stage(directory)
            with (directory/"Dockerfile").open("a") as out:
                print("ENV STACK_REUSE=" + ("1" if self.config["builds"] else "0"), file=out)

        previous = kit.stage
        kit.stage = context
        try:
            return super().build()
        finally:
            kit.stage = previous

    def up(self, service, *, recreate=False):
        if service == "sales" and not getattr(self, "prepared", False):
            self.compose("run", "--rm", "-T", "--no-deps", "init", "init", "stack")
            self.prepared = True
        super().up(service, recreate=recreate)

    def bench(self, mode):
        password = (self.keys/"login").read_bytes() if mode == "login" else b""
        result = self.execute("portal", "python", "bench.py", mode, input=password)
        if mode in ("raw", "split"):
            return json.loads(result)
        print(result.decode().strip(), flush=True)

    def ledger(self):
        data = kit.recovery.query(self, """
            SELECT count(*),md5(string_agg(to_jsonb(a)::text,'' ORDER BY to_jsonb(a)::text))
            FROM iiko_shared_fixture_attempt a;
            SELECT count(*),sum(total_amount) FROM sales_records;
            SELECT count(*) FROM wokker_iiko_kernel_lab.snapshot;
        """)
        if int(data.split(b"|")[0]) != 6:
            raise RuntimeError("unexpected synthetic admission count (expected six)")
        return data

    def cgroups(self):
        groups = []
        for name, cid in self.ids().items():
            info = json.loads(kit.run(*self.docker, "inspect", cid))[0]
            host = info["HostConfig"]
            assert not host["Privileged"] and not host["PortBindings"] and host["NetworkMode"] == "none"
            if name != "db":
                assert host["ReadonlyRootfs"] and "ALL" in host["CapDrop"]
            path = Path("/proc", str(info["State"]["Pid"]), "cgroup").read_text().strip()
            assert path.startswith("0::/") and cid in path
            group = Path("/sys/fs/cgroup", path[4:])
            quota, period = map(int, (group/"cpu.max").read_text().split())
            actual = (quota/period, int((group/"memory.max").read_text())/2**20, int((group/"pids.max").read_text()))
            assert actual == kit.capacity.LIMITS[name], (name, actual)
            groups.append(group)
        return groups

    def measure(self):
        groups = self.cgroups()

        def cpu():
            return sum(int((group/"cpu.stat").read_text().split()[1]) for group in groups)

        results = {name: [] for name in ("raw", "split")}
        for name in ("raw", "split", "split", "raw"):
            stop = threading.Event()
            memory = []

            def sample():
                while not stop.is_set():
                    memory.append(sum(int((g/"memory.current").read_text()) for g in groups))
                    stop.wait(.05)

            thread = threading.Thread(target=sample)
            start, ticks = time.monotonic(), cpu()
            thread.start()
            try:
                rows = self.bench(name)
            finally:
                stop.set()
                thread.join()
            results[name].append((rows, time.monotonic()-start, cpu()-ticks, max(memory)))
        summarize(results)

    def verify_stack(self):
        self.smoke("login")
        self.bench("login")
        before = self.starts()
        ledger = self.ledger()
        original = self.config["images"]["sales"]
        candidate = self.build()
        self.change("sales", candidate)
        assert self.execute("sales", "printenv", "STACK_REUSE").strip() == b"1"
        self.bench("parity")
        self.measure()
        self.compose("stop", "sales")
        self.smoke("down")
        self.bench("down")
        self.up("sales")
        self.bench("cold")
        self.smoke("read")
        self.change("sales", self.config["previous"]["sales"])
        assert self.config["images"]["sales"] == original
        assert self.execute("sales", "printenv", "STACK_REUSE").strip() == b"0"
        self.bench("read")
        assert self.ledger() == ledger
        assert [s for s, value in self.starts().items() if before[s] != value] == ["sales"]
        print("ROLLBACK_OK identical ledger, rows and totals", ledger.split(b"|")[0].decode(), "attempts")
        kit.recovery.query(self, """UPDATE users SET permissions='{"sales_access":false}' WHERE user_id=2""")
        self.bench("denied")
        self.bench("revoke")
        self.smoke("logout")


def summarize(results):
    def percentiles(values):
        numbers = sorted(values)
        return [numbers[math.ceil(q*len(numbers))-1] for q in (.50, .95)]

    times = {}
    counts = {}
    for name, batches in results.items():
        rows = [item for batch in batches for item in batch[0]]
        counts[name] = Counter(k for k, _ in rows)
        times[name] = percentiles(t for _, t in rows)
        cores = sum(b[2] for b in batches)/1e6/sum(b[1] for b in batches)
        peak = max(b[3] for b in batches)/2**20
        assert 0 < cores < 4 and 0 < peak < 8192
        print("ABBA", name, "n", len(rows), "P50/P95_ms", times[name],
              "mean_vCPU", round(cores, 3), "peak_MiB", round(peak, 1))
        print("ENDPOINTS", name, {k: percentiles(t for key,t in rows if key == k) for k in counts[name]})
    assert counts["raw"] == counts["split"] and len(counts["raw"]) == 14
    # Two ABBA blocks, four independent sessions, every form once per block.
    assert all(n == 8 for n in counts["raw"].values()), counts["raw"]
    improvement = [round(100*(1-b/a), 2) for a,b in zip(times["raw"], times["split"])]
    print("LATENCY_REDUCTION_PCT", improvement, "TARGET", "PASS" if min(improvement) >= 50 else "HOLD")


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--synthetic"]:
        raise SystemExit("OFF")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="wokker-stack-") as work:
        lab = Stack(Path(work))
        try:
            lab.install()
            lab.verify_stack()
        finally:
            lab.close()
