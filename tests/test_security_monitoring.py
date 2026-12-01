from datetime import datetime, timezone

import pytest

from utils import security_monitoring as monitoring


@pytest.mark.parametrize("reply,expected",[
    ("ClamAV 1.4.3/27700/Mon Nov 30 12:00:00 2026","fresh"),
    ("ClamAV 1.4.3/27700/Fri Nov 27 12:00:00 2026","stale"),
    ("ClamAV 1.4.3/27700/Wed Dec  2 12:00:00 2026","unknown"),
    ("ClamAV 1.4.3/27700/Mon Nov 99 12:00:00 2026","unknown"),
    ("COMMAND UNAVAILABLE","unknown"),
])
def test_database_age(monkeypatch,reply,expected):
    monkeypatch.setenv("MEDICAL_CLAMD_TIMEZONE","UTC")
    now=datetime(2026,12,1,12,tzinfo=timezone.utc)
    assert monitoring.parse_version(reply,now)["freshness"]==expected


def test_unknown_timezone_is_not_claimed_fresh(monkeypatch):
    monkeypatch.delenv("MEDICAL_CLAMD_TIMEZONE",raising=False)
    parsed=monitoring.parse_version("ClamAV 1.4.3/27700/Mon Nov 30 12:00:00 2026",
        datetime(2026,12,1,12,tzinfo=timezone.utc))
    assert parsed["freshness"]=="unknown"
    assert parsed["database_version"]=="27700"


def test_ping_without_version_is_not_fresh(monkeypatch):
    monkeypatch.setenv("MEDICAL_CLAMD_SOCKET","/fixture.sock")
    def command(path,cmd):
        if cmd==b"zPING\0":
            return "PONG"
        raise OSError("private diagnostic")
    monkeypatch.setattr(monitoring,"_command",command)
    data=monitoring.scanner_status()
    assert data["availability"]=="available" and data["freshness"]=="unknown"
    assert "private" not in str(data)
    assert "fixture.sock" not in str(data)


def test_missing_socket(monkeypatch):
    monkeypatch.delenv("MEDICAL_CLAMD_SOCKET",raising=False)
    assert monitoring.scanner_status()["availability"]=="not_configured"
