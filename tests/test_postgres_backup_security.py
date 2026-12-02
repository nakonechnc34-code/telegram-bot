"""Regression tests for backup client privacy and directory safeguards."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import postgres_cli

ROOT = Path(__file__).resolve().parents[1]


def test_private_service_file_and_cleanup(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:synthetic-password@localhost/example?sslmode=require")
    monkeypatch.setenv("RESTORE_DATABASE_URL", "synthetic-other-url")
    monkeypatch.setenv("PGPASSWORD", "synthetic-other-password")
    observed = []

    def fake_run(args, **kwargs):
        assert args == ["pg_dump", "--dbname=service=wokker_private", "--no-password", "--format=custom"]
        assert "DATABASE_URL" not in kwargs["env"]
        assert "RESTORE_DATABASE_URL" not in kwargs["env"]
        assert "PGPASSWORD" not in kwargs["env"]
        assert kwargs["stderr"] == subprocess.DEVNULL
        service = Path(kwargs["env"]["PGSERVICEFILE"])
        assert service.stat().st_mode & 0o777 == 0o600
        assert service.parent.stat().st_mode & 0o777 == 0o700
        assert "password=synthetic-password\n" in service.read_text()
        assert "dbname=example\n" in service.read_text()
        assert "sslmode=require\n" in service.read_text()
        observed.append(service)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(postgres_cli.subprocess, "run", fake_run)
    assert postgres_cli.run(["DATABASE_URL", "pg_dump", "--format=custom"]) == 0
    assert len(observed) == 1
    assert not observed[0].parent.exists()


@pytest.mark.parametrize("dsn", [
    "postgresql://test:synthetic%0Apassword@localhost/example",
    "service=external_service dbname=example",
    "host=localhost user=test",
])
def test_ambiguous_connections_fail_closed(monkeypatch, capsys, dsn):
    monkeypatch.setenv("DATABASE_URL", dsn)

    def unexpected(*args, **kwargs):
        pytest.fail("No client may run for an ambiguous connection")

    monkeypatch.setattr(postgres_cli.subprocess, "run", unexpected)
    assert postgres_cli.run(["DATABASE_URL", "pg_dump"]) != 0
    assert dsn not in capsys.readouterr().err


def test_client_error_is_generic(monkeypatch, capsys):
    monkeypatch.setenv("RESTORE_DATABASE_URL", "postgresql://test:synthetic-password@localhost/example")
    monkeypatch.setattr(postgres_cli.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    assert postgres_cli.run(["RESTORE_DATABASE_URL", "psql"]) == 1
    assert "synthetic-password" not in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "linux", reason="GNU shell utilities")
@pytest.mark.parametrize("kind", ["public", "symlink"])
def test_backup_rejects_unsafe_directory(tmp_path, kind):
    tools = tmp_path / "bin"
    tools.mkdir()
    marker = tmp_path / "called"
    for name in ("pg_dump", "pg_restore"):
        tool = tools / name
        tool.write_text('#!/bin/sh\ntouch "$CALLED"\nexit 88\n')
        tool.chmod(0o700)
    directory = tmp_path / "backup"
    if kind == "public":
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
    else:
        target = tmp_path / "target"
        target.mkdir(mode=0o700)
        directory.symlink_to(target, target_is_directory=True)
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"],
               DATABASE_URL="postgresql://test:synthetic-password@localhost/example",
               BACKUP_DIR=str(directory), CALLED=str(marker))
    result = subprocess.run(["bash", str(ROOT / "scripts" / "backup_postgres.sh")],
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "synthetic-password" not in result.stderr
    assert not marker.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="GNU shell utilities")
def test_restore_refuses_existing_objects(tmp_path):
    tools = tmp_path / "bin"
    tools.mkdir()
    marker = tmp_path / "restore-called"
    archive = tmp_path / "backup.dump"
    archive.touch()
    for name, script in {
        "pg_restore": '#!/bin/sh\n[ "$1" = "--list" ] && exit 0\ntouch "$CALLED"\nexit 88\n',
        "psql": '#!/bin/sh\nexit 88\n',
        "python3": '#!/bin/sh\n[ "$3" = "psql" ] && { printf "1\\n"; exit 0; }\ntouch "$CALLED"\nexit 88\n',
    }.items():
        tool = tools / name
        tool.write_text(script)
        tool.chmod(0o700)
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"],
               RESTORE_DATABASE_URL="postgresql://test:synthetic-password@localhost/example",
               CONFIRM_DISPOSABLE_RESTORE="YES", CALLED=str(marker))
    result = subprocess.run(["bash", str(ROOT / "scripts" / "verify_restore_postgres.sh"), str(archive)],
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "contains database objects" in result.stderr
    assert not marker.exists()
