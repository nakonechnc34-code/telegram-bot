"""Measure cgroup v2 usage, never substitute configured limits for observations."""
from concurrent.futures import ThreadPoolExecutor
import json
import time

# CPU quota, memory MiB, PID ceiling
LIMITS = {"portal": (0.75, 1024, 64), "sales": (0.75, 1024, 64),
          "iiko": (0.5, 512, 64), "db": (1.5, 3072, 160)}
MIB = 1024**2


def inspect(kit, run):
    ids = kit.ids()
    containers = json.loads(run(*kit.docker, "inspect", "--size", *ids.values()))
    images = set()
    for (name, container_id), data in zip(ids.items(), containers):
        cpu, mib, pids = LIMITS[name]
        cfg = data["HostConfig"]
        assert data["Id"] == container_id and data["State"]["Health"]["Status"] == "healthy"
        assert not cfg["Privileged"] and not cfg["PortBindings"] and cfg["PidsLimit"] == pids
        assert cfg["NanoCpus"] == int(cpu*1e9) and cfg["Memory"] == mib*MIB
        if name != "portal":
            assert cfg["NetworkMode"] == "none"
        else:
            assert json.loads(run(*kit.docker, "network", "inspect", cfg["NetworkMode"]))[0]["Internal"]
        if name != "db":
            assert cfg["ReadonlyRootfs"] and "ALL" in cfg["CapDrop"]
        assert kit.execute(name, "sh", "-ec", "awk '/^Uid:/{print $2}' /proc/1/status").strip() != b"0"
        images.add(data["Image"])
    image_bytes = sum(i["Size"] for i in json.loads(run(*kit.docker, "image", "inspect", *images)))
    data_bytes = int(kit.execute("db", "du", "-sk", "/var/lib/postgresql/data").split()[0])*1024
    writable = sum(item["SizeRw"] for item in containers)
    backup = (kit.home/"synthetic.aes").stat().st_size
    total = image_bytes + writable + data_bytes + backup
    assert min(image_bytes, data_bytes, backup) > 0 and 0 <= writable and total < 80_000_000_000
    print("DISK_BYTES images", image_bytes, "pgdata", data_bytes, "writable", writable,
          "backup", backup, "total", total, flush=True)


def measure(kit, run):
    ids = kit.ids()

    def sample(name):
        # /sys/fs/cgroup must belong to this container. In particular rootless
        # Docker without delegation can show the limits of the entire host.
        values = run(*kit.docker, "exec", ids[name], "sh", "-ec",
                     """cd /sys/fs/cgroup
                     cat cpu.max memory.max pids.max memory.peak
                     awk '$1=="usage_usec" {print $2}' cpu.stat""").split()
        quota, period, memory, pids, peak, usec = map(int, values)
        if (quota/period, memory/MIB, pids) != LIMITS[name]:
            raise RuntimeError("actual cgroup limits mismatch: " + name)
        return time.monotonic(), usec, peak

    with ThreadPoolExecutor(4) as executor:
        start = list(executor.map(sample, ids))
        for _ in range(3):
            kit.smoke("burst")
        end = list(executor.map(sample, ids))
    total_cpu = total_peak = 0
    for name, a, b in zip(ids, start, end):
        cores = (b[1]-a[1])/1e6/(b[0]-a[0])
        total_cpu += cores
        total_peak += b[2]
        print("CGROUP", name, "seconds", round(b[0]-a[0], 3), "mean_vCPU", round(cores, 4),
              "peak_MiB", round(b[2]/MIB, 2), flush=True)
    print("CAPACITY mean_vCPU", round(total_cpu, 4), "sum_peak_MiB", round(total_peak/MIB, 2), flush=True)
    assert 0 < total_cpu < 4 and 0 < total_peak < 8_000_000_000
