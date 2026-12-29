"""Separate disposable TLS fixture; the existing role and routing contract is unchanged."""
import hashlib
import os
from pathlib import Path

import pytest

from tests.test_portal_employee_auth_pool import (
    test_employee_auth_pool_direct_role_and_fail_closed_routing as _role_rehearsal,
)
from utils import direct_database_tls as primary, employee_auth_pool as pool


def test_custom_default_off_and_configuration_fences(monkeypatch, tmp_path):
    for key in (*pool._DIRECT_PINS, pool.DIRECT):
        monkeypatch.delenv(key, raising=False)
    assert not pool._direct_mode()
    with monkeypatch.context() as mp:
        mp.setenv(primary.MODE,"1")
        with pytest.raises(pool.Unavailable):
            pool._direct_mode()
    monkeypatch.setenv(pool.DIRECT_HOST, "db.employee.fixture.test")
    with pytest.raises(pool.Unavailable):
        pool._direct_mode()
    monkeypatch.setenv(pool.DIRECT, "1")
    path=tmp_path/"fixture.pem"
    path.write_bytes(b"synthetic config only")
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    raw="postgresql://fixture_auth:fixture-only@db.employee.fixture.test:5432/fixture_db?sslmode=verify-full"
    primary_raw=f"postgresql://{primary.ROLE}:fixture-only@db.employee.fixture.test:5432/fixture_db?sslmode=verify-full"
    settings={pool.DIRECT_DB:"fixture_db",pool.DIRECT_ROLE:"fixture_auth",
              pool.DIRECT_CA:str(path),pool.DIRECT_PIN:digest,pool.DSN:raw,
              primary.MODE:"1","RUN_MIGRATIONS":"false","DATABASE_URL":primary_raw,
              primary.PREFIX+"HOST":"db.employee.fixture.test",primary.PREFIX+"DB":"fixture_db",
              primary.PREFIX+"PORT":"5432",primary.PREFIX+"MAJOR":"17",
              primary.PREFIX+"CA_FILE":str(path),primary.PREFIX+"CA_SHA256":digest}
    for key in tuple(os.environ):
        if key.startswith("PG"):
            monkeypatch.delenv(key)
    for key,value in settings.items():
        monkeypatch.setenv(key,value)
    target=pool._custom_target(raw,pool._connection_parameters(raw))
    assert pool._direct_unchanged(target)
    assert target.role=="fixture_auth" and target.major==17
    monkeypatch.setenv(pool.DIRECT_ROLE,"other")
    assert not pool._direct_unchanged(target)
    with pytest.raises(pool.Unavailable):
        pool._custom_target(raw,pool._connection_parameters(raw))


@pytest.mark.skipif(not os.getenv("WOKKER_EMPLOYEE_AUTH_TLS_FIXTURE_CA"),
                    reason="requires disposable TLS PG fixture")
def test_custom_tls_actual_employee_auth_role_and_routing(monkeypatch):
    assert Path(os.environ["WOKKER_EMPLOYEE_AUTH_TLS_FIXTURE_CA"]).is_file()
    _role_rehearsal(monkeypatch,custom=True)
