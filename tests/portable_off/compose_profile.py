"""Keep resource limits, mounts and role separation of the #930 fixture."""
import yaml

from context import ROOT


def compose():
    base = yaml.safe_load((ROOT / "deploy/vps13/compose.yml").read_text())
    services = base["services"]
    db = services["db"]
    db["volumes"].remove("data:/var/lib/postgresql/data")
    db["tmpfs"] = ["/var/lib/postgresql/data:size=1536m,nosuid,nodev,noexec"]
    for service in services.values():
        service.pop("networks", None)
        service.update(network_mode="none", pull_policy="never", restart="no")
        service["volumes"].append("${SECRETS}/empty:/etc/resolv.conf:ro")
    services["init"]["image"] = services["iiko"]["image"]
    services["init"]["user"] = "10004:10004"
    services["portal"]["environment"] = dict(services["portal"]["environment"],
                                               API_RATE_LIMIT_PER_MINUTE="10000",
                                               PYTHON_DOTENV_DISABLED="1")
    services["sales"]["healthcheck"] = dict(services["sales"]["healthcheck"],
        test=["CMD-SHELL", "test -S /reader/mobile.sock && python health.py"])
    return {"services": services, "volumes": {"pg": {}, "ipc": {}}}
