"""Shared SQL authorization of work sources, without app/config/DB imports."""
from datetime import date
import re

from utils.portal_staff_orders_policy import native_staff_access,queue_reader,role_for
from utils.portal_policy import Role
from utils.schedule_access import publication_start
from utils.wokker_notification_contract import Event,Kind,LiveAccess,eligible,event_enabled,restaurant_ref

_SCHEDULE = re.compile(r"pub:([0-9a-f]{64}):([0-9]{4}-[0-9]{2}-[0-9]{2}):([1-9][0-9]{0,9})")
_ORDER = re.compile(r"order:([1-9][0-9]{0,18}):([a-f0-9]{64})")
_NEWS = re.compile(r"news:([1-9][0-9]{0,18})")
_MAX_BIGINT = 9223372036854775807
_RESTAURANT_ACTIVE = """lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'
    AND lower(COALESCE(r.force_status,'open')) NOT IN ('closed','temporarily_closed','temporary_closed')"""
KINDS={Kind.SCHEDULE_PUBLISHED,Kind.ORDER_SUBMITTED,Kind.NEWS_PUBLISHED}


def _scope_reads(event,account,staff_access):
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
        published = yield (False,f"""SELECT (SELECT max(p.revision) FROM schedule_day_publications p
                                WHERE p.restaurant_key=r.key AND p.work_date=%s) AS revision
                         FROM restaurants r WHERE r.key=%s AND {_RESTAURANT_ACTIVE}
                         AND %s >= (CURRENT_TIMESTAMP AT TIME ZONE 'Europe/Moscow')::date""",
                    (day, point, day))
        if not published or published["revision"] != int(ident[3]) or not staff_access(account):
            return None
        if role is Role.MANAGER:
            managers = yield (True,"""SELECT user_id, position, is_super_admin FROM users
                            WHERE restaurant_key=%s AND login IS NOT NULL AND COALESCE(is_fired,FALSE)=FALSE""", (point,))
            assigned = [row["user_id"] for row in managers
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
        matching = yield (False,f"""SELECT 1 FROM procurement_orders o JOIN restaurants r ON r.key=o.restaurant_key
                       WHERE o.batch_id=%s AND o.restaurant_key=%s AND o.cancelled_at IS NULL
                         AND COALESCE(o.created_by_territory,FALSE)=FALSE AND r.territory_manager_id=%s
                         AND {_RESTAURANT_ACTIVE}""", (int(ident[1]), point, who))
        return LiveAccess(active_staff=True, role=role.value, primary_restaurant=primary,
                          manages_source_order_restaurant=matching is not None)
    if event.kind == Kind.NEWS_PUBLISHED:
        ident = _NEWS.fullmatch(event.occurrence)
        if not ident or int(ident[1]) > _MAX_BIGINT or not staff_access(account):
            return None
        matching = yield (False,f"""SELECT 1 FROM news n LEFT JOIN restaurants r ON r.key=n.restaurant_key
                        WHERE n.id=%s AND n.status='published'
                          AND NULLIF(n.restaurant_key,'') IS NOT DISTINCT FROM %s
                          AND (NULLIF(n.restaurant_key,'') IS NULL OR
                              (n.restaurant_key=%s AND r.key IS NOT NULL AND {_RESTAURANT_ACTIVE}))""",
                    (int(ident[1]),point,primary))
        return LiveAccess(active_staff=True,role=role.value,primary_restaurant=primary,
                          can_read_current_news=matching is not None)
    return None



def _bind(query,args):
    parts=query.split("%s")
    if len(parts)!=len(args)+1 or ";" in query:
        raise ValueError("Expected fixed canonical read")
    return "".join(part+(f"${i+1}" if i<len(args) else "") for i,part in enumerate(parts))


def load_scope(cur,event,account,*,staff_access=native_staff_access):
    reads=_scope_reads(event,account,staff_access)
    response=None
    while True:
        try:
            multi,query,args=reads.send(response)
        except StopIteration as complete:
            return complete.value
        cur.execute(query,args)
        response=cur.fetchall() if multi else cur.fetchone()


async def _load_scope_async(conn,event,account):
    reads=_scope_reads(event,account,native_staff_access)
    response=None
    while True:
        try:
            multi,query,args=reads.send(response)
        except StopIteration as complete:
            return complete.value
        fetch=conn.fetch if multi else conn.fetchrow
        response=await fetch(_bind(query,args),*args,timeout=2)


async def approved_registration(conn,event,user_id):
    """Recheck scope/consent from a short transaction; return no provider token."""
    if not conn.is_in_transaction() or event.kind not in KINDS or not event_enabled(event.kind):
        return None
    from config import SESSION_TTL_DAYS

    records=await conn.fetch("""WITH current_devices AS MATERIALIZED (
        SELECT u.user_id,u.login,u.position,u.restaurant_key,u.is_fired,u.is_super_admin,
                                          d.session_key,d.token_digest
        FROM users u JOIN web_sessions s ON s.user_id=u.user_id
        JOIN wokker_native_push_devices d ON d.session_key=s.token
        WHERE u.user_id=$1 AND d.work_consent AND d.expires_at>clock_timestamp()
          AND s.last_used_at>clock_timestamp()-$2::integer*interval '1 day'
        ORDER BY d.token_digest LIMIT 2 FOR SHARE OF d,s,u
        ) SELECT * FROM current_devices WHERE (SELECT count(*) FROM current_devices)=1""",user_id,SESSION_TTL_DAYS,timeout=2)
    if len(records)!=1:
        return None
    account=dict(records[0])
    session_key,digest=account.pop("session_key"),account.pop("token_digest")
    if account.get("is_fired") or not (account.get("login") or "").strip():
        return None
    scope=await _load_scope_async(conn,event,account)
    if not event_enabled(event.kind) or scope is None or not eligible(event,scope):
        return None
    return session_key,digest


async def authorize_live_device(conn,lease):
    """Trusted callback in the same async transaction as the durable send boundary.

    Select exactly one current enrolled device. Token is returned to this trusted
    in-process caller only, after canonical policy; no general token access API.
    """
    if not conn.is_in_transaction():
        raise RuntimeError("Notification authorization requires a transaction")
    outbox=await conn.fetchrow("""SELECT o.kind,o.occurrence,o.restaurant_key
        FROM wokker_notification_outbox o JOIN wokker_notification_deliveries q ON q.outbox_id=o.id
        WHERE o.id=$1 AND q.user_id=$2 AND q.generation=$3 AND q.state='leased'
          AND q.lease_until>clock_timestamp() AND o.created_at>now()-interval '2 days'
        FOR SHARE OF o,q""",lease.outbox_id,lease.user_id,lease.generation,timeout=2)
    if not outbox:
        return None
    try:
        event=Event(Kind(outbox["kind"]),outbox["occurrence"],outbox["restaurant_key"])
    except (ValueError,TypeError):
        return None
    if event.kind not in KINDS or not event_enabled(event.kind):
        return None
    target=await approved_registration(conn,event,lease.user_id)
    if target is None:
        return None
    session_key,digest=target
    from config import SESSION_TTL_DAYS

    token=await conn.fetchval("""SELECT d.provider_token FROM wokker_native_push_devices d
        JOIN web_sessions s ON s.token=d.session_key
        WHERE d.session_key=$1 AND d.token_digest=$2 AND d.work_consent
          AND d.expires_at>clock_timestamp()
          AND s.last_used_at>clock_timestamp()-$3::integer*interval '1 day'""",
                              session_key,digest,SESSION_TTL_DAYS,timeout=2)
    if not isinstance(token,str) or not re.fullmatch(r"[A-Za-z0-9_:.-]{20,4096}",token):
        return None
    return token


def admit(cur,event,user_id,session_key):
    """Fixed columns, current consent, no token returned. Requires reviewed lock privileges."""
    if event.kind not in KINDS or not event_enabled(event.kind):
        return False
    from config import SESSION_TTL_DAYS

    cur.execute("""SELECT u.user_id,u.login,u.position,u.restaurant_key,u.is_fired,u.is_super_admin
                   FROM users u JOIN web_sessions s ON s.user_id=u.user_id
                   JOIN wokker_native_push_devices d ON d.session_key=s.token
                   WHERE u.user_id=%s AND d.session_key=%s
                     AND d.work_consent AND d.expires_at>clock_timestamp()
                     AND s.last_used_at>clock_timestamp()-%s::integer*interval '1 day'
                   FOR SHARE OF d,s,u""", (user_id,session_key,SESSION_TTL_DAYS))
    account=cur.fetchone()
    if not account or account.get("is_fired") or not (account.get("login") or "").strip():
        return False
    scope=load_scope(cur,event,account)
    return scope is not None and eligible(event,scope)
