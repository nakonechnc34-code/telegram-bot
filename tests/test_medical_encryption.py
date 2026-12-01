import base64
import json
import secrets
import uuid

import pytest

from utils.medical_encryption import (
    MedicalEncryptionError, decrypt_document, encrypt_document, load_keyring,
)


def configure(monkeypatch, keys, active):
    monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS", json.dumps({
        name: base64.b64encode(key).decode("ascii") for name, key in keys.items()
    }))
    monkeypatch.setenv("MEDICAL_ENCRYPTION_ACTIVE_KEY", active)


def test_random_nonce_and_key_version_selection(monkeypatch):
    keys = {"v1": secrets.token_bytes(32), "v2": secrets.token_bytes(32)}
    configure(monkeypatch, keys, "v1")
    doc = str(uuid.uuid4())
    data = b"synthetic medical fixture"
    first = encrypt_document(doc, 42, "application/pdf", data)
    second = encrypt_document(doc, 42, "application/pdf", data)
    assert first[1] != second[1]
    assert first[2] != second[2]
    configure(monkeypatch, keys, "v2")
    assert decrypt_document(doc, 42, "application/pdf", *first) == data
    new = encrypt_document(doc, 42, "application/pdf", data)
    assert new[0] == "v2"
    assert decrypt_document(doc, 42, "application/pdf", *new) == data
    configure(monkeypatch, {"v2": keys["v2"]}, "v2")
    with pytest.raises(MedicalEncryptionError):
        decrypt_document(doc, 42, "application/pdf", *first)


@pytest.mark.parametrize("change", ["document","employee","mime","nonce","ciphertext","size","key"])
def test_authenticated_binding_rejects_tampering(monkeypatch, change):
    configure(monkeypatch, {"v1": secrets.token_bytes(32), "v2": secrets.token_bytes(32)}, "v1")
    doc = str(uuid.uuid4())
    arguments = [doc, 42, "application/pdf", *encrypt_document(doc,42,"application/pdf",b"fixture")]
    index, value = {
        "document": (0, str(uuid.uuid4())), "employee": (1,43), "mime": (2,"image/png"),
        "key": (3,"v2"), "nonce": (4,bytes([arguments[4][0]^1])+arguments[4][1:]),
        "ciphertext": (5,bytes([arguments[5][0]^1])+arguments[5][1:]),
        "size": (6,arguments[6]+1),
    }[change]
    arguments[index] = value
    with pytest.raises(MedicalEncryptionError):
        decrypt_document(*arguments)


@pytest.mark.parametrize("mode", ["missing","invalid","short","duplicate","unknown_active","same_key"])
def test_invalid_keyring_is_rejected(monkeypatch, mode):
    key = secrets.token_bytes(32)
    configure(monkeypatch, {"v1":key}, "v1")
    if mode == "missing":
        monkeypatch.delenv("MEDICAL_ENCRYPTION_KEYS")
    elif mode == "invalid":
        monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS","not json")
    elif mode == "short":
        configure(monkeypatch, {"v1":b"short"}, "v1")
    elif mode == "duplicate":
        encoded = base64.b64encode(key).decode("ascii")
        monkeypatch.setenv("MEDICAL_ENCRYPTION_KEYS",'{"v1":"'+encoded+'","v1":"'+encoded+'"}')
    elif mode == "unknown_active":
        monkeypatch.setenv("MEDICAL_ENCRYPTION_ACTIVE_KEY","missing")
    else:
        configure(monkeypatch, {"v1":key,"v2":key}, "v1")
    with pytest.raises(MedicalEncryptionError, match="configuration unavailable"):
        load_keyring()
