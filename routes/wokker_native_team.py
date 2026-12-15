"""Read-only native team directory, limited to existing genuine owner access."""
from psycopg2.extras import RealDictCursor

from db import get_conn
from utils.auth_helpers import operations_admin


def owner_team_allowed(account, home):
    return (account.get("is_super_admin") is True
            and operations_admin(account) and "team" in home["tiles"])


def read_team(account):
    position = (account.get("position") or "").lower()
    shift = "управляющий сменой" in position
    territory = "территориальный" in position and not shift
    with get_conn() as db, db.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""
            SELECT left(u.full_name, 180) AS full_name, left(u.position, 140) AS position,
                   left(r.name, 140) AS restaurant_name
              FROM users u LEFT JOIN restaurants r ON r.key = u.restaurant_key
             WHERE u.user_id <> %(uid)s AND u.login IS NOT NULL AND NOT coalesce(u.is_fired,false)
               AND NOT coalesce(u.is_admin,false) AND NOT coalesce(u.is_super_admin,false)
               AND lower(btrim(coalesce(u.position,''))) <> 'тайный гость'
               AND (r.key IS NULL OR (coalesce(r.force_status,'open') <> 'closed'
                    AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'))
               AND (NOT %(shift)s OR u.restaurant_key = %(restaurant)s)
               AND (NOT %(territory)s OR r.territory_manager_id = %(uid)s)
               AND EXISTS (SELECT 1 FROM users owner WHERE owner.user_id = %(uid)s
                            AND owner.is_super_admin IS TRUE AND NOT coalesce(owner.is_fired,false))
             ORDER BY u.full_name, u.user_id LIMIT 301
        """, {"uid":account["user_id"], "shift":shift, "territory":territory,
              "restaurant":account.get("restaurant_key")})
        rows = cur.fetchall()
    return {"items": [dict(row) for row in rows[:300]], "has_more": len(rows) > 300}
