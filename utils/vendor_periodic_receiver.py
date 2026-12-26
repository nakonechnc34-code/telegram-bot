"""Authorized long-lived staged transport; owner review remains mandatory.

Periodic health monitor is independently opt-in. It sends fixed failure
alerts only to the explicitly pinned existing primary group, never reviews.
"""
import asyncio
from datetime import datetime,timedelta,timezone
import hashlib
import ipaddress
import logging
import os
from uuid import UUID,uuid4
from psycopg2.extras import RealDictCursor

from utils import vendor_periodic_stage as stage
from utils import vendor_reverse_snapshot as wire
from utils import vendor_reverse_snapshot_worker as legacy
from utils import vendor_reverse_tls_probe as tls

PREFIX="WOKKER_VENDOR_PERIODIC_"
LOG=logging.getLogger(__name__)

def config(env=None,stamp=None,*,review=False):
    e=os.environ if env is None else env
    stamp=stage.now() if stamp is None else stamp
    if e.get(PREFIX+"TRANSPORT_ALLOWED")!="1" or e.get(tls.PREFIX+"ENABLED")=="1" or e.get(legacy.PREFIX+"ENABLED")=="1":return None
    if review and (e.get(legacy.PREFIX+"REVIEW_ENABLED")!="1" or e.get("WOKKER_VENDOR_OBSERVATION_SEND")!="0"):return None
    from utils import vendor_observation_transport as obs
    try:
        ident=e[PREFIX+"RUN_ID"]
        if str(UUID(ident))!=ident:return None
        address=ipaddress.IPv4Address(e[PREFIX+"IP"])
        if not address.is_global or address.is_multicast or address.is_reserved:return None
        until=stage.timestamp(e[PREFIX+"UNTIL"])
        if not stamp<until<=stamp+timedelta(days=31):return None
        pins=obs.config(e)
        token=e[PREFIX+"TOKEN"]
        if not legacy.TOKEN.fullmatch(token):return None
        obs.authenticate("WokkerVendorObservation "+token,pins)
        creds=[e[PREFIX+x] for x in ("SERVER_CA_PEM","CLIENT_CERT_PEM","CLIENT_KEY_PEM")]
        if any(type(x) is not str or not 1<=len(x)<=16384 for x in creds):return None
        digest=hashlib.sha256()
        for value in (token,*creds,pins[3],pins[4].hex()):
            raw=value.encode("utf-8");digest.update(len(raw).to_bytes(4,"big"));digest.update(raw)
        return legacy.Config(ident,str(address),until,pins[:3],digest.digest())
    except Exception:return None

def review_context():
    """Never allow two competing authenticated source configurations."""
    previous=legacy.config(review=True)
    if os.getenv(PREFIX+"TRANSPORT_ALLOWED")!="1":
        return (previous,legacy.PREFIX) if previous is not None else (None,None)
    if previous is not None:return None,None
    current=config(review=True)
    return (current,PREFIX) if current is not None else (None,None)

def client_context(prefix):
    return tls.client_context({tls.PREFIX+k:os.environ[prefix+k] for k in ("SERVER_CA_PEM","CLIENT_CERT_PEM","CLIENT_KEY_PEM")})

async def health():
    stamp=stage.now()
    if os.getenv(PREFIX+"TRANSPORT_ALLOWED")!="1":
        return stage.health("stopped","permission_required",stamp) if os.getenv(PREFIX+"HEALTH_MONITOR")=="1" else {"available":False}
    initial=config()
    if initial is None:return stage.health("stopped","permission_required",stamp)
    try:
        ctx=client_context(PREFIX)
        raw=await legacy._exchange(initial.address,legacy.PORT,ctx,"GET",stage.HEALTH_PATH,max_body=4096)
        if config()!=initial:return stage.health("stopped","permission_changed",stage.now())
        return stage.valid_health(raw,stage.now())
    except asyncio.CancelledError:raise
    except Exception:return stage.health("stopped","source_unavailable",stage.now())

def owner_health(key,uid):
    from routes import vendor_reviews as v
    v.verify_identity(key,uid)
    result=asyncio.run(health())
    v.verify_identity(key,uid)
    if result.get("available") is not False and result.get("last_success") is None:
        cached=last_verified(key,uid)
        if cached is not None:result["last_success"]=cached.isoformat()
    result.pop("snapshot_sha256",None)
    return result

INCIDENT="wokker_vendor_reviews.order_observation_health_incident"
STATUS="wokker_vendor_reviews.order_observation_health_status"

def alert_enabled():
    return os.getenv(PREFIX+"HEALTH_ALERT_ALLOWED")=="1"

def _monitor_context(cur,require_alert=False):
    from routes import vendor_reviews as v,yandex_ratings as r
    from utils import vendor_observation_transport as obs
    if os.getenv(PREFIX+"HEALTH_MONITOR")!="1" or (require_alert and not alert_enabled()):raise v.Conflict
    # Alert configuration is separate from permission to collect source data:
    # revocation of that permission itself must be observable.
    cfg=obs._configured_pins(os.environ)
    pinned=cfg[1]
    if require_alert and os.getenv(PREFIX+"HEALTH_ALERT_BINDING","")!=pinned:raise v.Conflict
    cur.execute("SET LOCAL lock_timeout='2s'")
    cur.execute("SET LOCAL statement_timeout='10s'")
    for lock in (572440190,572440191,572440192,572440193):
        cur.execute("SELECT pg_advisory_xact_lock(%s)",(lock,))
    uid=v.owner()
    if not uid or uid!=r.owner():raise v.Conflict
    r.owner_current(cur,uid)
    b=v.lock_binding(cur,uid,pinned)
    if not b or b["test_state"]!="sent" or not b["test_receipt"] or not b["vendor_enabled"]:raise v.Conflict
    v.target_ok(cur,b["chat_id"],b["topic_id"])
    if not v.observation_delivery_territory(cur,b)["ready"]:raise v.Conflict
    return uid,b,pinned

def record(status,stamp=None):
    """Persist only aggregate current status; no identities or guest data."""
    from utils.yandex_db import get_conn
    if status.get("state") not in ("healthy","checking","stopped") or status.get("reason") not in stage.REASONS:return
    stamp=stamp or stage.now()
    last=stage.timestamp(status["last_success"]) if status.get("last_success") else None
    if last and last>stamp+timedelta(seconds=30):return
    if last and last>stamp:stamp=last
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        uid,b,rev=_monitor_context(cur)
        cur.execute("INSERT INTO "+STATUS+""" AS h (singleton,owner_id,binding_revision,checked_at,last_success_at,state,reason)
                   VALUES(true,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(singleton) DO UPDATE SET owner_id=EXCLUDED.owner_id,binding_revision=EXCLUDED.binding_revision,
                   checked_at=EXCLUDED.checked_at,last_success_at=CASE WHEN
                   h.owner_id=EXCLUDED.owner_id AND h.binding_revision=EXCLUDED.binding_revision
                   THEN GREATEST(h.last_success_at,EXCLUDED.last_success_at) ELSE EXCLUDED.last_success_at END,
                   state=EXCLUDED.state,reason=EXCLUDED.reason WHERE h.checked_at<=EXCLUDED.checked_at""",
                   (uid,rev,stamp,last,status["state"],status["reason"]))
        return stamp if cur.rowcount==1 else None

def last_verified(key,uid):
    from routes import vendor_reviews as v
    from utils.yandex_db import get_conn
    try:
        with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
            v.actor(cur,key,uid)
            cur.execute("SELECT to_regclass(%s) AS relation",(STATUS,))
            if not cur.fetchone()["relation"]:return None
            b=v.lock_binding(cur,uid)
            if not b:return None
            cur.execute("SELECT last_success_at FROM "+STATUS+" WHERE singleton AND owner_id=%s AND binding_revision=%s",(uid,str(b["revision"])))
            row=cur.fetchone();return row["last_success_at"] if row else None
    except PermissionError:raise
    except Exception:return None

def alert(status,checked_at,stamp=None):
    """One durable attempted claim per uninterrupted failure; no retry on unknown."""
    from routes import vendor_reviews as v
    from utils.yandex_db import get_conn
    if not alert_enabled() or checked_at is None or status.get("state") not in ("healthy","stopped"):return
    if status["state"]=="stopped" and status.get("reason") not in stage.REASONS:return
    stamp=stamp or stage.now()
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        uid,b,rev=_monitor_context(cur,True)
        cur.execute("SELECT checked_at,state,reason FROM "+STATUS+" WHERE singleton AND owner_id=%s AND binding_revision=%s FOR UPDATE",(uid,rev))
        live=cur.fetchone()
        if not live or live["checked_at"]!=checked_at or live["state"]!=status["state"] or live["reason"]!=status["reason"]:return
        cur.execute("SELECT * FROM "+INCIDENT+" WHERE closed_at IS NULL FOR UPDATE")
        previous=cur.fetchone()
        if previous and (previous["owner_id"]!=uid or str(previous["binding_revision"])!=rev
                         or previous["chat_id"]!=b["chat_id"] or previous["topic_id"]!=b["topic_id"]):
            raise v.Conflict # never redirect an existing incident
        if status["state"]=="healthy":
            if previous:cur.execute("UPDATE "+INCIDENT+" SET closed_at=%s WHERE incident_id=%s",(stamp,str(previous["incident_id"])))
            return
        if previous:return
        ident=str(uuid4())
        cur.execute("INSERT INTO "+INCIDENT+""" (incident_id,owner_id,binding_revision,chat_id,topic_id,reason,opened_at,state)
                   VALUES(%s,%s,%s,%s,%s,%s,%s,'attempted')""",(ident,uid,rev,b["chat_id"],b["topic_id"],status["reason"],stamp))
    with get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        uid,b,rev=_monitor_context(cur,True)
        cur.execute("SELECT checked_at,state,reason FROM "+STATUS+" WHERE singleton AND owner_id=%s AND binding_revision=%s FOR UPDATE",(uid,rev))
        live=cur.fetchone()
        if not live or live["state"]!="stopped" or live["checked_at"]!=checked_at or live["reason"]!=status["reason"]:raise v.Conflict
        cur.execute("SELECT * FROM "+INCIDENT+" WHERE incident_id=%s FOR UPDATE",(ident,))
        saved=cur.fetchone()
        if (not saved or saved["state"]!="attempted" or saved["closed_at"] is not None
                or saved["owner_id"]!=uid or str(saved["binding_revision"])!=rev
                or saved["chat_id"]!=b["chat_id"] or saved["topic_id"]!=b["topic_id"]):raise v.Conflict
        reasons={"activity_blocked":"Яндекс ограничил доступ","auth_or_origin_changed":"Требуется проверка авторизации",
                 "permission_expired":"Срок разрешения истёк","permission_required":"Нет подтверждённого доступа",
                 "permission_changed":"Настройки доступа изменились","comment_unverified":"Не подтверждена структура комментария",
                 "source_incomplete":"Неполная проверка источника","observation_changed":"Наблюдаемые данные изменились",
                 "heartbeat_stale":"Сбор остановился или устарел","operator_stopped":"Сбор остановлен"}
        message="<b>WOKKER · Vendor</b>\n⚠️ "+reasons.get(saved["reason"],"Проверка источника недоступна")+".\nНовые отзывы не подтверждены. Требуется проверка."
        try:
            client=v.api();v.verify_group(client,b["chat_id"])
            receipt=v.send(client,b["chat_id"],b["topic_id"],message)
        except Exception:receipt=None
        good=type(receipt) is int and receipt>0
        cur.execute("UPDATE "+INCIDENT+" SET state=%s,receipt=%s WHERE incident_id=%s AND state='attempted'",
                    ("sent" if good else "unconfirmed",receipt if good else None,ident))

async def monitor():
    """Real service worker; default OFF, no actual provider/Telegram call unless enabled."""
    while os.getenv(PREFIX+"HEALTH_MONITOR")=="1":
        started=asyncio.get_running_loop().time()
        data=await health()
        if data.get("state")=="stopped":LOG.warning("Vendor periodic: %s",data["reason"])
        elif data.get("available") is False:LOG.warning("Vendor periodic: transport_disabled")
        if data.get("available") is False:data=stage.health("stopped","permission_required",stage.now())
        checked_at=None
        try:checked_at=await asyncio.to_thread(record,data)
        except Exception:LOG.warning("Vendor periodic: health_status_unconfirmed")
        if alert_enabled() and checked_at is not None:
            try:
                await asyncio.to_thread(alert,data,checked_at)
            except Exception:LOG.warning("Vendor periodic: health_alert_unconfirmed_or_not_permitted")
        await asyncio.sleep(max(1,stage.INTERVAL-(asyncio.get_running_loop().time()-started)))
