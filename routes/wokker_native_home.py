"""Metadata and narrow read-only Android views; not module entry points or new grants."""
import re

from psycopg2.extras import RealDictCursor

from db import get_conn
from routes.control import is_auditor
from routes.portal_access import role_for
from routes.portal_pilot import connected_for
from utils.auth_helpers import _is_tu, operations_admin
from utils.portal_policy import Role
from utils.portal_staff_orders_policy import native_staff_access

_HOME_ORDER = ("orders", "control", "schedule", "standards", "team")
_RESTAURANT_ACTIVE = """lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
    AND lower(COALESCE(r.force_status,'open')) NOT IN ('closed','temporarily_closed','temporary_closed')"""


def home_access(account):
    role = role_for(account.get("position"), account.get("is_super_admin") is True)
    # No Android guest or auditor rollout in this workspace change. Existing
    # authority to start native Sales is separately evaluated by its adapter.
    if role == Role.GUEST or is_auditor(account):
        return {"tiles": [], "directory": False, "news": False}
    _, connected = connected_for(account, primary=True)
    enabled = set(connected)
    staff = native_staff_access(account)
    if staff:
        enabled.add("standards")
        position = (account.get("position") or "").lower()
        # Same role and established gate that control the mobile staff team tile.
        if role in {Role.MANAGER, Role.TERRITORY, Role.HR, Role.PROJECT, Role.OWNER} and (
            operations_admin(account) or "территориальный" in position or "управляющий сменой" in position
        ):
            enabled.add("team")
    # Presentation only: an explicit future tile grants no navigation or API.
    previews = []
    if staff:
        previews = [key for key in ("time", "academy") if key in enabled]
        if role == Role.MANAGER:
            previews.append("sales")
            if "time" not in previews:
                previews.append("time")
        if " ".join(position.split()) in {"повар холодного цеха", "повар горячего цеха"}:
            previews.append("schedule")
    return {"tiles": [key for key in _HOME_ORDER if key in enabled], "preview_tiles": previews,
            "directory": staff, "news": staff, "position": account.get("position") or ""}


_MAP_ORGANIZATION = re.compile(r"(?:[a-zA-Z0-9_-]{1,120}/)?[0-9]{3,24}")

def _map_organization(value):
    org = value.strip().strip("/") if isinstance(value, str) else ""
    return org if _MAP_ORGANIZATION.fullmatch(org) else None


def read_directory(account):
    # Same territorial restriction as the mobile staff directory, returning a
    # strictly smaller public restaurant projection (never staff or manager IDs).
    territory = account["user_id"] if _is_tu(account) else None
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT r.key,r.name,r.address,r.hours,r.phone,r.org
            FROM restaurants r WHERE {_RESTAURANT_ACTIVE}
            AND (%s::bigint IS NULL OR r.territory_manager_id=%s)
            ORDER BY r.sort,r.name,r.key LIMIT 200""", (territory, territory))
        items = []
        for record in cur.fetchall():
            row = dict(record)
            saved_org = row.pop("org", None)
            org = _map_organization(saved_org) if territory is not None else None
            if org is not None:
                row["map_org"] = org
            items.append(row)
        return {"items": items}


def read_news(account):
    # Read only one genuinely published item in the established audience.
    # This preview does not publish scheduled news or expose file links.
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT left(n.title,240) AS title,n.created_at FROM news n
            LEFT JOIN restaurants r ON r.key=n.restaurant_key
            WHERE n.status='published' AND (
                NULLIF(n.restaurant_key,'') IS NULL OR
                (n.restaurant_key=%s AND r.key IS NOT NULL AND {_RESTAURANT_ACTIVE}))
            ORDER BY n.created_at DESC NULLS LAST,n.id DESC LIMIT 1""", (account.get("restaurant_key"),))
        row = cur.fetchone()
    if not row:
        return {"item": None}
    return {"item": {"title": row["title"], "published_at": (
        row["created_at"].isoformat() if row["created_at"] else None)}}
