"""Synthetic exporter only, never establishes a DB connection or writes a file."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
import re

SQL = (Path(__file__).parent / "export_fixture.sql").read_text()


@dataclass(frozen=True)
class Proof:
    restaurant_key: str
    day: date
    revision: str
    turnover: Decimal
    row_count: int
    explicitly_empty: bool


@dataclass(frozen=True)
class Projection:
    restaurant_key: str
    day: date
    revision: str
    turnover: Decimal
    complete: bool


async def export_fixture(conn, proof):
    """Review a synthetic, frozen independent oracle against the actual aggregate.

    This cannot attest live completeness or revisions. The proof is a fixture
    oracle, not inferred from amount/count. No real DSN, role/login or export
    endpoint is provided. The caller must not provide a real connection.
    """
    if (type(proof) is not Proof or type(proof.day) is not date
            or type(proof.restaurant_key) is not str or not re.fullmatch(r"[a-z0-9_-]{1,150}", proof.restaurant_key)
            or not re.fullmatch(r"[0-9a-f]{64}", proof.revision)
            or type(proof.turnover) is not Decimal or not proof.turnover.is_finite()
            or type(proof.row_count) is not int or proof.row_count < 0
            or type(proof.explicitly_empty) is not bool
            or (proof.row_count == 0) != proof.explicitly_empty
            or (proof.explicitly_empty and proof.turnover != Decimal(0))):
        raise ValueError("fixture proof refused")
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        # The export oracle and matching synthetic row counts are not permission
        # to run this query against a different database.
        ok = await conn.fetchval("""SELECT current_database()='sales_history_export_fixture'
          AND current_user='sales_history_export_reader' AND session_user=current_user
          AND inet_server_addr() IS NULL AND current_setting('listen_addresses')=''
          AND current_setting('server_version_num')::int/10000=17
          AND current_setting('transaction_read_only')='on'""")
        if ok is not True:
            raise RuntimeError("fixture identity refused")
        row = await conn.fetchrow(SQL, proof.restaurant_key, proof.day)
        if (row is None or row["row_count"] != proof.row_count
                or row["amount_count"] != proof.row_count
                or row["turnover"] != proof.turnover):
            raise RuntimeError("fixture parity HOLD")
        # No employee, user, raw row, session or credential passes this boundary.
        return Projection(proof.restaurant_key, proof.day, proof.revision, row["turnover"], True)
