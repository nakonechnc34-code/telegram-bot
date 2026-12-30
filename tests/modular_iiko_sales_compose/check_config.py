"""Static compose structure: no publicly published or cross-module TCP endpoints."""
import json,sys
c=json.load(sys.stdin); s=c["services"]
assert set(s)=={"db","collector","sales","portal","smoke"}
assert set(c["networks"])=={"collector_db","sales_db","entry"}
assert all(n["internal"] is True for n in c["networks"].values())
expected={"db":{"collector_db","sales_db"},"collector":{"collector_db"},"sales":{"sales_db"},"portal":{"entry"},"smoke":{"entry"}}
for name,svc in s.items():
    assert not svc.get("ports") and not svc.get("expose") and not svc.get("privileged") and not svc.get("network_mode") and not svc.get("pid")
    assert set(svc["networks"])==expected[name]
    assert svc.get("mem_limit") and svc.get("cpus") and svc.get("pids_limit")
    assert all(v.get("source")!="/var/run/docker.sock" for v in svc.get("volumes",[]))
    if name!="db":
        assert svc["read_only"] is True and svc["user"] in ("10001:10001","10002:11002","10003:10003","10004:10004")
        assert svc["cap_drop"]==["ALL"] and "no-new-privileges:true" in svc["security_opt"]
assert (s["collector"].get("scale",s["collector"].get("deploy",{}).get("replicas"))==1) and s["collector"]["container_name"].endswith("-collector")
for name in ("sales","portal","smoke"):
    assert not any(k in s[name].get("environment",{}) for k in ("IIKO_CLOUD_APP_ID","IIKO_CLOUD_API_KEY","IIKO_CLOUD_CLIENT_SECRET","DATABASE_URL"))
print("PRIVATE_COMPOSE_CONFIG_OK")
