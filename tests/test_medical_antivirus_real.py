"""Integration test against a real clamd engine with a synthetic local signature.

No real medical data or malware; no external signature downloads in this test.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import pytest

from utils.medical_antivirus import scan_payload


@pytest.mark.skipif(os.getenv("RUN_REAL_CLAMD_TEST") != "1", reason="real clamd not requested")
def test_real_local_clamd_clean_blocked_and_unavailable(monkeypatch):
    clamd = shutil.which("clamd")
    assert clamd, "Real scanner was explicitly requested but clamd is missing"
    with tempfile.TemporaryDirectory(prefix="wokker-av-", dir="/tmp") as directory:
        root = Path(directory)
        signatures = root / "db"
        signatures.mkdir(mode=0o700)
        blocked = b"WOKKER synthetic harmless antivirus integration fixture"
        clean = b"WOKKER clean synthetic integration fixture"
        digest = hashlib.md5(blocked, usedforsecurity=False).hexdigest()
        (signatures / "fixture.hdb").write_text(
            f"{digest}:{len(blocked)}:Wokker.Test.Harmless\n", encoding="ascii")
        sock = root / "clamd.sock"
        config = root / "clamd.conf"
        config.write_text(
            f"Foreground yes\nDatabaseDirectory {signatures}\nLocalSocket {sock}\n"
            "LocalSocketMode 0600\nFixStaleSocket yes\nMaxThreads 2\nMaxQueue 8\n"
            "StreamMaxLength 10M\nMaxFileSize 10M\nMaxScanSize 100M\n"
            "AlertExceedsMax yes\nAlertEncrypted yes\n", encoding="ascii")
        monkeypatch.setenv("MEDICAL_CLAMD_SOCKET", str(sock))
        with (root / "daemon.log").open("wb") as log:
            proc = subprocess.Popen([clamd, "--config-file=" + str(config)], stdout=log, stderr=log)
            try:
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        pytest.fail("clamd exited before becoming ready")
                    if sock.exists() and scan_payload(clean) == "clean":
                        break
                    time.sleep(0.25)
                else:
                    pytest.fail("clamd did not become ready")
                assert scan_payload(blocked) == "blocked"
                assert scan_payload(clean) == "clean"
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
        assert scan_payload(clean) == "unavailable"
