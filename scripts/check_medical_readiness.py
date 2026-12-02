"""Verify configured medical encryption and local scanner without touching stored data.

Run inside the isolated staging application environment. Only fixed check names
and pass/fail states are emitted. Never print keys, paths, or exception details.
This does not certify key retention, real medical documents or backup recovery.
"""
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def check_readiness():
    from utils.medical_encryption import load_keyring, encrypt_document, decrypt_document
    from utils.medical_antivirus import scan_payload
    from utils.security_monitoring import scanner_status

    checks = {"keyring": False, "encryption_round_trip": False,
              "scanner_available": False, "signature_freshness": False,
              "clean_fixture_scan": False}
    fixture = b"WOKKER harmless infrastructure readiness fixture"
    try:
        load_keyring()
        checks["keyring"] = True
        document = uuid.uuid4()
        key_id, nonce, ciphertext, size = encrypt_document(
            document, 1, "application/pdf", fixture)
        checks["encryption_round_trip"] = (
            ciphertext != fixture and decrypt_document(
                document, 1, "application/pdf", key_id, nonce, ciphertext, size) == fixture)
    except Exception:
        pass
    try:
        status = scanner_status()
        checks["scanner_available"] = status.get("availability") == "available"
        checks["signature_freshness"] = (
            checks["scanner_available"] and status.get("freshness") == "fresh")
        if checks["scanner_available"]:
            checks["clean_fixture_scan"] = scan_payload(fixture) == "clean"
    except Exception:
        pass
    return checks


def main():
    try:
        checks = check_readiness()
    except Exception:
        print(json.dumps({"ready": False, "configuration_import": False}))
        return 1
    ready = all(checks.values())
    print(json.dumps({"ready": ready, "checks": checks}, sort_keys=True))
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
