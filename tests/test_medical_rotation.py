import pytest

from scripts.rotate_medical_documents import staging_dsn
from utils.medical_encryption import MedicalEncryptionError


@pytest.mark.parametrize("env,dsn", [
    ("production", "postgresql://test@cnpg-wokker-test-db-rw/fixture"),
    ("staging", "postgresql://test@production-db/fixture"),
    ("staging", "postgresql://test@cnpg-wokker-test-db-rw/fixture?host=production-db"),
    ("staging", "postgresql://test@cnpg-wokker-test-db-rw"),
    ("staging", ""),
])
def test_rotation_refuses_unapproved_database(monkeypatch, env, dsn):
    monkeypatch.setenv("ENV",env)
    monkeypatch.setenv("MEDICAL_ROTATION_DSN",dsn)
    with pytest.raises(MedicalEncryptionError):
        staging_dsn()


def test_rotation_accepts_only_explicit_staging_dsn(monkeypatch):
    monkeypatch.setenv("ENV","staging")
    dsn="postgresql://fixture@cnpg-wokker-test-db-rw/fixture"
    monkeypatch.setenv("MEDICAL_ROTATION_DSN",dsn)
    assert staging_dsn()==(dsn,"fixture","fixture")
