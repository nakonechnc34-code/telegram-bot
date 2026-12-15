"""Read-only native team directory, for owners and assigned territories."""
from psycopg2.extras import RealDictCursor

from db import get_conn
from routes.portal_access import role_for
from utils.auth_helpers import operations_admin
from utils.portal_policy import Role


def team_allowed(account, home):
    if account.get("is_fired") or "team" not in home["tiles"]:
        return False
    if account.get("is_super_admin") is True:
        return operations_admin(account)
    return role_for(account.get("position")) is Role.TERRITORY


def read_team(account):
    position = (account.get("position") or "").lower()
    shift = "управляющий сменой" in position
    owner = account.get("is_super_admin") is True
    territory = not owner or ("территориальный" in position and not shift)
    if not owner and role_for(position) is not Role.TERRITORY:
        return {"items": [], "has_more": False}
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT left(u.full_name, 180) AS full_name, u.position,
                   left(r.name, 140) AS restaurant_name
              FROM users u LEFT JOIN restaurants r ON r.key = u.restaurant_key
             WHERE u.user_id <> %(uid)s AND u.login IS NOT NULL AND NOT coalesce(u.is_fired,false)
               AND NOT coalesce(u.is_admin,false) AND NOT coalesce(u.is_super_admin,false)
               AND lower(btrim(coalesce(u.position,''))) <> 'тайный гость'
               AND (r.key IS NULL OR (lower(btrim(coalesce(r.force_status,'open'))) NOT IN
                    ('closed','temporary_closed','temporarily_closed')
                    AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'))
               AND (NOT %(shift)s OR u.restaurant_key = %(restaurant)s)
               AND (NOT %(territory)s OR r.territory_manager_id = %(uid)s)
               AND EXISTS (SELECT 1 FROM users owner WHERE owner.user_id = %(uid)s
                            AND owner.is_super_admin = %(owner)s AND NOT coalesce(owner.is_fired,false)
                            AND owner.position IS NOT DISTINCT FROM %(actor_position)s)
             ORDER BY u.full_name, u.user_id LIMIT 301
        """, {"uid":account["user_id"], "shift":shift, "territory":territory,
              "restaurant":account.get("restaurant_key"), "owner":owner,
              "actor_position":account.get("position")})
        rows = cur.fetchall()
    # PostgreSQL with LC_CTYPE=C cannot case-fold Cyrillic. Exclude guest
    # identities on the application side as well, including extra whitespace.
    rows = [row for row in rows if role_for(row["position"]) is not Role.GUEST
            and (row["restaurant_name"] or "").strip().casefold() != "офис"]
    return {"items": [{**row, "position": row["position"][:140] if row["position"] else row["position"]}
                      for row in rows[:300]], "has_more": len(rows) > 300}
