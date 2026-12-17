"""Shared SQL authorization of work sources, without app/config/DB imports."""
from datetime import date
import re

from utils.portal_staff_orders_policy import native_staff_access,queue_reader,role_for
from utils.portal_policy import Role
from utils.schedule_access import publication_start
from utils.wokker_notification_contract import Kind,LiveAccess,eligible,event_enabled,restaurant_ref

_SCHEDULE = re.compile(r"pub:([0-9a-f]{64}):([0-9]{4}-[0-9]{2}-[0-9]{2}):([1-9][0-9]{0,9})")
_ORDER = re.compile(r"order:([1-9][0-9]{0,18}):([a-f0-9]{64})")
_NEWS = re.compile(r"news:([1-9][0-9]{0,18})")
_MAX_BIGINT = 9223372036854775807
_RESTAURANT_ACTIVE = """lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
    AND lower(COALESCE(r.force_status,'open')) NOT IN ('closed','temporarily_closed','temporary_closed')"""
KINDS={Kind.SCHEDULE_PUBLISHED,Kind.ORDER_SUBMITTED,Kind.NEWS_PUBLISHED}


def load_scope(cur,event,account,*,staff_access=native_staff_access):
    position = " ".join((account.get("position") or "").casefold().split())
    if position=="аудитор":
        return None
    role=role_for(position,account.get("is_super_admin") is True)
    who,primary,point=account["user_id"],account.get("restaurant_key"),event.restaurant_key
    if event.kind == Kind.SCHEDULE_PUBLISHED:
        ident, start = _SCHEDULE.fullmatch(event.occurrence), publication_start()
        if not ident or not start or primary != point or ident[1] != restaurant_ref(point):
            return None
        try:
            day = date.fromisoformat(ident[2])
        except ValueError:
            return None
        if day < start or int(ident[3]) >= 2**31:
            return None
        cur.execute(f"""SELECT (SELECT max(p.revision) FROM schedule_day_publications p
                                WHERE p.restaurant_key=r.key AND p.work_date=%s) AS revision
                         FROM restaurants r WHERE r.key=%s AND {_RESTAURANT_ACTIVE}
                         AND %s >= (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date""",
                    (day, point, day))
        published = cur.fetchone()
        if not published or published["revision"] != int(ident[3]) or not staff_access(account):
            return None
        if role is Role.MANAGER:
            cur.execute("""SELECT user_id, position, is_super_admin FROM users
                            WHERE restaurant_key=%s AND login IS NOT NULL AND COALESCE(is_fired,FALSE)=FALSE""", (point,))
            assigned = [row["user_id"] for row in cur.fetchall()
                        if role_for(row["position"], row["is_super_admin"] is True) is Role.MANAGER]
            # An ambiguous shift-manager mapping is not permission to broadcast.
            return LiveAccess(active_staff=True, role=role.value, primary_restaurant=primary,
                              assigned_shift_manager=assigned == [who])
        return LiveAccess(active_staff=True, role=role.value, primary_restaurant=primary,
                          can_read_personal_schedule=True)
    if event.kind == Kind.ORDER_SUBMITTED:
        ident = _ORDER.fullmatch(event.occurrence)
        if not ident or int(ident[1]) > _MAX_BIGINT or ident[2] != restaurant_ref(point) or queue_reader(account) is not Role.TERRITORY:
            return None
        cur.execute(f"""SELECT 1 FROM procurement_orders o JOIN restaurants r ON r.key=o.restaurant_key
                       WHERE o.batch_id=%s AND o.restaurant_key=%s AND o.cancelled_at IS NULL
                         AND COALESCE(o.created_by_territory,FALSE)=FALSE AND r.territory_manager_id=%s
                         AND {_RESTAURANT_ACTIVE}""", (int(ident[1]), point, who))
        return LiveAccess(active_staff=True, role=role.value, primary_restaurant=primary,
                          manages_source_order_restaurant=cur.fetchone() is not None)
    if event.kind == Kind.NEWS_PUBLISHED:
        ident = _NEWS.fullmatch(event.occurrence)
        if not ident or int(ident[1]) > _MAX_BIGINT or not staff_access(account):
            return None
        cur.execute(f"""SELECT 1 FROM news n LEFT JOIN restaurants r ON r.key=n.restaurant_key
                        WHERE n.id=%s AND n.status='published'
                          AND NULLIF(n.restaurant_key,'') IS NOT DISTINCT FROM %s
                          AND (NULLIF(n.restaurant_key,'') IS NULL OR
                              (n.restaurant_key=%s AND r.key IS NOT NULL AND {_RESTAURANT_ACTIVE}))""",
                    (int(ident[1]),point,primary))
        return LiveAccess(active_staff=True,role=role.value,primary_restaurant=primary,
                          can_read_current_news=cur.fetchone() is not None)
    return None


def admit(cur,event,user_id,session_key):
    """Fixed columns, current consent, no token returned. Requires reviewed lock privileges."""
    if event.kind not in KINDS or not event_enabled(event.kind):
        return False
    cur.execute("""SELECT u.user_id,u.login,u.position,u.restaurant_key,u.is_fired,u.is_super_admin
                   FROM users u JOIN web_sessions s ON s.user_id=u.user_id
                   JOIN wokker_native_push_devices d ON d.session_key=s.token
                   WHERE u.user_id=%s AND d.session_key=%s
                     AND d.work_consent AND d.expires_at>now() FOR SHARE OF d,s,u""",
                (user_id,session_key))
    account=cur.fetchone()
    if not account or account.get("is_fired") or not (account.get("login") or "").strip():
        return False
    scope=load_scope(cur,event,account)
    return scope is not None and eligible(event,scope)
