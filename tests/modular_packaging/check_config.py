"""Validate all effective Compose service/network edges, not just YAML shape."""
import json
import sys

config = json.load(open(sys.argv[1]))
s, n = config["services"], config["networks"]
assert set(s) == {"db", "core", "sales", "control", "gateway"}
assert set(n) == {"gateway_core", "core_db", "sales_db", "control_db", "ingress"}
expected = {"db": {"core_db", "sales_db", "control_db"},
            "core": {"core_db", "gateway_core"}, "sales": {"sales_db"},
            "control": {"control_db"}, "gateway": {"gateway_core", "ingress"}}
assert all(set(s[k]["networks"]) == v for k, v in expected.items())
assert all(n[k].get("internal") is True for k in n if k != "ingress")
for name, service in s.items():
    assert service.get("profiles") == ["fixture"]
    assert not service.get("privileged") and not service.get("network_mode") and not service.get("pid")
    assert service.get("mem_limit") and service.get("cpus")
    if name != "gateway":
        assert not service.get("ports")
    assert not any(v.get("target") == "/var/run/docker.sock" for v in service.get("volumes", []))
for name in ("core", "sales", "control"):
    service = s[name]
    assert service["read_only"] and service["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in service["security_opt"]
    assert service["environment"]["RUN_MIGRATIONS"] == "false"
    assert service["environment"]["WOKKER_MODULE_FIXTURE"] == "1"
    assert "DATABASE_URL" not in service["environment"]
    assert service["command"] == ["python", "/fixture.py"]
assert [s[k]["user"] for k in ("core","sales","control")] == [
    "10001:10001","10002:11002","10003:11003"]
assert set(s["core"]["group_add"]) == {"11002","11003"}
assert s["core"]["volumes"][0]["read_only"] and s["core"]["volumes"][1]["read_only"]
assert len(s["gateway"]["ports"]) == 1
port = s["gateway"]["ports"][0]
assert port["host_ip"] == "127.0.0.1" and int(port["published"]) == 18443 and port["target"] == 8443
# Sum limits, not average observed fixture usage.
assert sum(float(v["cpus"]) for v in s.values()) <= 4.0
assert sum(int(v["mem_limit"]) for v in s.values()) <= 6 * 1024**3
print("PRIVATE_COMPOSE_CONFIG_OK")
