"""Run PostgreSQL backup clients without credentials in command-line arguments."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from psycopg2.extensions import parse_dsn


def run(argv):
    if len(argv) < 2:
        return 2
    variable, client, *args = argv
    if variable not in ("DATABASE_URL", "RESTORE_DATABASE_URL"):
        return 2
    if client not in ("pg_dump", "pg_restore", "psql"):
        return 2
    try:
        options = parse_dsn(os.environ[variable])
        if "service" in options or not options.get("dbname"):
            raise ValueError("Explicit database required")
        # A libpq service file is line-based. Reject ambiguous values instead of
        # silently changing connection parameters or accepting injected entries.
        for key, value in options.items():
            if (not key.isidentifier() or value != value.strip()
                    or any(ord(char) < 32 or ord(char) == 127 for char in value)):
                raise ValueError("Unsupported connection parameter")
        with tempfile.TemporaryDirectory(prefix="wokker-pg-") as directory:
            service = Path(directory) / "pg_service.conf"
            fd = os.open(service, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write("[wokker_private]\n")
                for key, value in options.items():
                    file.write(f"{key}={value}\n")
            env = dict(os.environ)
            for name in ("DATABASE_URL", "RESTORE_DATABASE_URL", "PGSERVICE", "PGPASSWORD"):
                env.pop(name, None)
            env["PGSERVICEFILE"] = str(service)
            result = subprocess.run(
                [client, "--dbname=service=wokker_private", "--no-password", *args],
                env=env, stderr=subprocess.DEVNULL, check=False,
            )
            if result.returncode:
                print("PostgreSQL client failed; inspect restricted diagnostics.", file=sys.stderr)
            return result.returncode
    except Exception:
        print("PostgreSQL client setup failed; inspect restricted configuration.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
