import copy
from datetime import datetime, timezone

import pytest

from scripts.dependency_audit_disposition import DEADLINE, disposition, release_available

NOW = datetime(2026, 12, 28, 20, tzinfo=timezone.utc)
RELEASES = {"info": {"name": "Pillow"}, "releases": {"13.0.0": [{}]}}
REPORT = {"dependencies": [
    {"name": "pillow", "version": "13.0.0", "vulns": [
        {"id": "CVE-2026-137940", "aliases": ["GHSA-rr9w-vmjp-9cg9"], "fix_versions": []}]},
    {"name": "aiohttp", "version": "3.14.0", "vulns": []},
], "fixes": []}


def decide(report=REPORT, code=1, now=NOW, releases=RELEASES):
    return disposition(report, code, now, lambda: releases)[0]


def test_exact_approved_finding_and_fresh_release_inventory():
    assert decide()
    assert "NOT FIXED" in disposition(REPORT, 1, NOW, lambda: RELEASES)[1]


def test_unaffected_clean_audit():
    report = copy.deepcopy(REPORT)
    report["dependencies"][0]["vulns"] = []
    assert decide(report, 0, DEADLINE)
    assert not decide(report, 1)
    assert not decide(REPORT, 0)


@pytest.mark.parametrize("field,value", [
    ("name", "different"), ("version", "12.3.0"), ("version", "13.0.0.post1"),
])
def test_other_package_or_version_blocked(field, value):
    report = copy.deepcopy(REPORT)
    report["dependencies"][0][field] = value
    assert not decide(report)


@pytest.mark.parametrize("field,value", [
    ("id", "CVE-2026-999999"), ("aliases", ["CVE-2026-999999"]),
    ("fix_versions", ["13.1.0"]),
])
def test_other_advisory_or_reported_fix_blocked(field, value):
    report = copy.deepcopy(REPORT)
    report["dependencies"][0]["vulns"][0][field] = value
    assert not decide(report)


def test_second_finding_in_same_or_different_package_blocked():
    for index in (0, 1):
        report = copy.deepcopy(REPORT)
        report["dependencies"][index]["vulns"].append(
            {"id": "CVE-2026-999999", "aliases": [], "fix_versions": []})
        assert not decide(report)


def test_expiration():
    assert not decide(now=DEADLINE)


@pytest.mark.parametrize("version", ["13.0.1", "13.1.0", "14.0.0"])
def test_new_stable_release_ends_acceptance(version):
    releases = copy.deepcopy(RELEASES)
    releases["releases"][version] = [{}]
    assert release_available(releases)
    assert not decide(releases=releases)


def test_pre_release_does_not_count_as_stable():
    releases = copy.deepcopy(RELEASES)
    releases["releases"]["13.1.0rc1"] = [{}]
    assert decide(releases=releases)


def test_unaudited_dependency_and_bad_audit_code_fail_closed():
    report = copy.deepcopy(REPORT)
    report["dependencies"].append({"name": "unknown", "skip_reason": "no audit"})
    with pytest.raises(ValueError):
        decide(report)
    with pytest.raises(ValueError):
        decide(code=2)


@pytest.mark.parametrize("report", [{}, {"dependencies": [], "fixes": []},
                                    {"dependencies": [{}], "fixes": []}])
def test_invalid_reports_fail_closed(report):
    with pytest.raises((ValueError, KeyError)):
        decide(report)


def test_unknown_release_inventory_or_network_error_blocks_exception():
    with pytest.raises(KeyError):
        decide(releases={})
    def unavailable():
        raise OSError("network")
    with pytest.raises(OSError):
        disposition(REPORT, 1, NOW, unavailable)
