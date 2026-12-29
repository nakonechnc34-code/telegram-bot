"""Explicitly pinned Supabase root certificate selector, no network fetch."""
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re

FILE_ENV="WOKKER_IIKO_SHARED_ADMISSION_CA_FILE"
HASH_ENV="WOKKER_IIKO_SHARED_ADMISSION_CA_SHA256"
BUNDLE_SELECTOR="bundled"
BUNDLE_SHA256="700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7"


def candidate_path():
    value=os.getenv(FILE_ENV,"")
    if value==BUNDLE_SELECTOR:
        # Fixed repository asset relative to actual deployed module. No user
        # input in this path, no guessed /app or remote certificate download.
        return Path(__file__).resolve().parents[1]/"certs"/"supabase-prod-ca-2021.crt"
    p=Path(value)
    if not value or not p.is_absolute():
        raise ValueError()
    return p


def validated_path():
    expected=os.getenv(HASH_ENV,"")
    if (not re.fullmatch(r"[0-9a-f]{64}",expected)
            or (os.getenv(FILE_ENV)==BUNDLE_SELECTOR and not hmac.compare_digest(expected,BUNDLE_SHA256))):
        raise ValueError()
    p=candidate_path()
    if not p.is_absolute() or p.is_symlink() or not p.is_file() or p.stat().st_mode&0o022:
        raise ValueError()
    with p.open("rb") as file:
        body=file.read(65537)
    if not body or len(body)>65536 or not hmac.compare_digest(sha256(body).hexdigest(),expected):
        raise ValueError()
    return str(p)
