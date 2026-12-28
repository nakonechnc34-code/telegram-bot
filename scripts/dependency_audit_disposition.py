"""Temporary, owner-approved risk disposition for one dependency advisory.

The upstream audit is always executed in full; findings and raw output remain visible.
No application behavior or dependency is changed here.
"""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from packaging.version import Version

DEADLINE = datetime(2027, 1, 4, 21, tzinfo=timezone.utc)  # 05 Jan, 00:00 Moscow
APPROVED_IDS = {"CVE-2026-137940", "GHSA-rr9w-vmjp-9cg9"}
PYPI = "https://pypi.org/pypi/Pillow/json"


def release_available(payload):
    if payload["info"]["name"].lower() != "pillow":
        raise ValueError("unexpected project")
    releases = payload["releases"]
    if not isinstance(releases, dict) or not releases.get("13.0.0"):
        raise ValueError("incomplete release inventory")
    for number, files in releases.items():
        version = Version(number)
        if not isinstance(files, list):
            raise ValueError("incomplete release inventory")
        if version > Version("13.0.0") and not version.is_prerelease and files:
            return True
    return False


def fetch_releases():
    with urlopen(PYPI, timeout=15) as response:
        return json.load(response)


def disposition(report, returncode, now, releases=fetch_releases):
    """Return a true result only for a complete clean audit or the active exception."""
    if returncode not in (0, 1):
        raise ValueError("unexpected audit exit status")
    deps = report["dependencies"]
    if not isinstance(deps, list) or not deps or report.get("fixes") != []:
        raise ValueError("missing or unexpected audit inventory/fixes")
    findings = []
    packages = set()
    for dep in deps:
        if not isinstance(dep, dict) or "skip_reason" in dep:
            raise ValueError("unaudited dependency")
        name, version, vulns = dep["name"], dep["version"], dep["vulns"]
        if not isinstance(name, str) or not name or not isinstance(version, str) or not version:
            raise ValueError("invalid dependency")
        if name.lower() in packages or not isinstance(vulns, list):
            raise ValueError("ambiguous dependency inventory")
        packages.add(name.lower())
        for vuln in vulns:
            findings.append((name.lower(), version, vuln))
    if returncode == 0:
        return not findings, "clean audit" if not findings else "inconsistent audit status"
    if len(findings) != 1:
        return False, "multiple findings or inconsistent audit status"
    name, version, vuln = findings[0]
    if not isinstance(vuln, dict):
        raise ValueError("unexpected advisory")
    aliases = vuln["aliases"]
    fixes = vuln["fix_versions"]
    if not isinstance(aliases, list) or not isinstance(fixes, list):
        raise ValueError("invalid advisory metadata")
    if (name, version) != ("pillow", "13.0.0") or vuln["id"] not in APPROVED_IDS or not set(aliases) <= APPROVED_IDS:
        return False, "finding outside approved exception"
    if fixes or now >= DEADLINE:
        return False, "fix reported or risk acceptance expired"
    if release_available(releases()):
        return False, "new stable Pillow release exists; confirm and upgrade"
    return True, "TEMPORARILY ACCEPTED (NOT FIXED): Pillow 13.0.0 CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9; expires 2027-01-05 00:00 MSK or earlier fix"


def main():
    result = subprocess.run(
        [sys.executable, "-m", "pip_audit", "--strict", "--format=json",
         "--aliases=on", "--desc=on", "--progress-spinner=off"],
        stdout=subprocess.PIPE, text=True, check=False,
    )
    Path("dependency-audit-report.json").write_text(result.stdout, encoding="utf-8")
    print("Unfiltered audit exit status:", result.returncode, flush=True)
    print(result.stdout, flush=True)
    try:
        ok, reason = disposition(json.loads(result.stdout), result.returncode, datetime.now(timezone.utc))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print("Audit disposition blocked:", type(exc).__name__, flush=True)
        return 1
    print(reason, flush=True)
    if not ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
