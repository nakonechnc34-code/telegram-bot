"""Approved business contacts only; never inherit staff or operational scope."""
import re

from psycopg2.extras import RealDictCursor

from db import get_conn


DIRECTORY_SQL = """SELECT key,name,address,hours,phone,org FROM restaurants
    WHERE lower(btrim(COALESCE(force_status,'open'))) NOT IN ('closed','temporary_closed','temporarily_closed')
      AND lower(btrim(key)) <> 'office'
      AND translate(btrim(name),'ОФИС','офис') <> 'офис'
    ORDER BY sort,name,key"""
_MAP_ORGANIZATION = re.compile(r"(?:[a-zA-Z0-9_-]{1,120}/)?[0-9]{3,24}")


def public_directory(records, *, native=False):
    items = []
    for source in records:
        row = {field: source.get(field) for field in ("key","name","address","hours","phone")}
        raw = source.get("org")
        candidate = raw.strip().strip("/") if isinstance(raw, str) else ""
        org = candidate if _MAP_ORGANIZATION.fullmatch(candidate) else None
        if not native:
            row["org"] = org
        elif org is not None:
            row["map_org"] = org
        items.append(row)
    return items


def read_public_directory(*, native=False):
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(DIRECTORY_SQL)
        return public_directory(cur.fetchall(), native=native)
