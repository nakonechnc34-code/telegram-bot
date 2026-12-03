import base64
import json
import secrets

import pytest

from scripts import check_medical_readiness as readiness
from utils import medical_antivirus, security_monitoring


@pytest.fixture
def configured(monkeypatch):
    encoded = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS", json.dumps({"fixture": encoded}))
    monkeypatch.setenv("MEDICAL_ENCRYPTION_ACTIVE_KEY", "fixture")
    monkeypatch.setattr(security_monitoring, "scanner_status",
                        lambda: {"availability": "available", "freshness": "fresh"})
    monkeypatch.setattr(medical_antivirus, "scan_payload", lambda payload: "clean")
    return encoded


def test_preflight_valid_configuration(configured, capsys):
    assert readiness.main() == 0
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["ready"] is True
    assert len(result["checks"]) == 5
    assert all(result["checks"].values())
    assert configured not in output


@pytest.mark.parametrize("failure,check", [
    ("missing_key", "keyring"),
    ("scanner_unavailable", "scanner_available"),
    ("stale", "signature_freshness"),
    ("unknown", "signature_freshness"),
    ("blocked", "clean_fixture_scan"),
    ("scan_error", "clean_fixture_scan"),
])
def test_preflight_rejects_unready_configuration(configured, monkeypatch, capsys, failure, check):
    if failure == "missing_key":
        monkeypatch.delenv("MEDICAL_ENCRYPTION_KEYS")
    elif failure == "scanner_unavailable":
        monkeypatch.setattr(security_monitoring, "scanner_status",
                            lambda: {"availability": "unavailable", "freshness": "unknown"})
    elif failure in ("stale", "unknown"):
        monkeypatch.setattr(security_monitoring, "scanner_status",
                            lambda: {"availability": "available", "freshness": failure})
    elif failure == "blocked":
        monkeypatch.setattr(medical_antivirus, "scan_payload", lambda payload: "blocked")
    else:
        def fail(payload):
            raise OSError("sensitive fixture diagnostic")
        monkeypatch.setattr(medical_antivirus, "scan_payload", fail)
    assert readiness.main() == 1
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["ready"] is False
    assert result["checks"][check] is False
    assert configured not in output
    assert "sensitive fixture diagnostic" not in output


def test_preflight_import_error_does_not_disclose_details(monkeypatch, capsys):
    def fail():
        raise RuntimeError("sensitive fixture configuration")
    monkeypatch.setattr(readiness, "check_readiness", fail)
    assert readiness.main() == 1
    assert json.loads(capsys.readouterr().out) == {"ready": False, "configuration_import": False}
