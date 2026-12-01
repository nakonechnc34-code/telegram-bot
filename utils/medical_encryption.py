"""Authenticated encryption for medical scan payloads. Keys live outside PostgreSQL."""
import base64
import binascii
import json
import os
import re
import uuid

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class MedicalEncryptionError(Exception):
    """No sensitive material or configuration values in the exception message."""


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key identifier")
        result[key] = value
    return result


def load_keyring():
    try:
        raw = json.loads(os.environ.get("MEDICAL_ENCRYPTION_KEYS", ""),
                         object_pairs_hook=_unique_pairs)
        active = os.environ.get("MEDICAL_ENCRYPTION_ACTIVE_KEY", "")
        if not isinstance(raw, dict) or not 1 <= len(raw) <= 32 or active not in raw:
            raise ValueError()
        keys = {}
        for identifier, encoded in raw.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identifier) or not isinstance(encoded, str):
                raise ValueError()
            key = base64.b64decode(encoded, validate=True)
            if len(key) != 32 or key in keys.values():
                raise ValueError()
            keys[identifier] = key
        return active, keys
    except (ValueError, TypeError, binascii.Error):
        raise MedicalEncryptionError("Medical encryption configuration unavailable") from None


def associated_data(document_id, employee_id, media_type, size, key_id):
    return json.dumps(["wokker-medical-v1", str(uuid.UUID(str(document_id))),
                       int(employee_id), media_type, int(size), key_id],
                      ensure_ascii=True, separators=(",", ":")).encode("ascii")


def encrypt_document(document_id, employee_id, media_type, payload):
    active, keys = load_keyring()
    nonce = os.urandom(12)
    size = len(payload)
    ciphertext = AESGCM(keys[active]).encrypt(
        nonce, payload, associated_data(document_id, employee_id, media_type, size, active))
    return active, nonce, ciphertext, size


def decrypt_document(document_id, employee_id, media_type, key_id, nonce, ciphertext, size):
    if key_id is None or nonce is None or size is None:
        raise MedicalEncryptionError("Medical document requires secure migration")
    _, keys = load_keyring()
    if key_id not in keys:
        raise MedicalEncryptionError("Medical document key unavailable")
    try:
        if not 0 < size <= 10 * 1024 * 1024 or len(nonce) != 12 or len(ciphertext) != size + 16:
            raise ValueError()
        return AESGCM(keys[key_id]).decrypt(
            bytes(nonce), bytes(ciphertext),
            associated_data(document_id, employee_id, media_type, size, key_id))
    except (InvalidTag, ValueError, TypeError):
        raise MedicalEncryptionError("Medical document integrity verification failed") from None
