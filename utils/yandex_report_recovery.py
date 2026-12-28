"""A one-shot owner recovery of an operator-proven pre-upload failure.

No generic replay of attempted dispatches. Original history is immutable.
"""
import base64
from datetime import datetime, date, timedelta, timezone
import hashlib
from io import BytesIO
import json
import os
import re
from time import monotonic, sleep

from PIL import Image, ImageDraw
from psycopg2 import DatabaseError
from psycopg2.extras import RealDictCursor
from routes import yandex_ratings as r
from utils import yandex_rating_image as image
from utils import yandex_review_digest as digest


FLAG="WOKKER_YANDEX_REPORT_RECOVERY"
SCOPE="WOKKER_YANDEX_REPORT_RECOVERY_SCOPE"
HEX=re.compile(r"[0-9a-f]{64}")
FIELDS=frozenset({"owner_id","schedule_id","revision","report_date","scheduled_at",
                 "chat_id","topic_id","not_before","until","evidence"})
TABLE="wokker_yandex_ratings.proven_unsent_recovery"


def stamp(value):
    if type(value) is not str:
        raise r.Conflict
    result=datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise r.Conflict
    return result


def grant(now):
    if os.getenv(FLAG)!="1" or not r.worker_enabled():
        raise r.Conflict
    raw=os.getenv(SCOPE,"")
    if len(raw)>4096:
        raise r.Conflict
    try:
        g=json.loads(raw,object_pairs_hook=r.unique_pairs)
        if type(g) is not dict or set(g)!=FIELDS:
            raise r.Conflict
        day=date.fromisoformat(g["report_date"])
        if day.isoformat()!=g["report_date"] or day!=now.astimezone(r.MOSCOW).date():
            raise r.Conflict
        at=stamp(g["scheduled_at"]).astimezone(r.MOSCOW);start=stamp(g["not_before"]);end=stamp(g["until"])
        if (at.astimezone(r.MOSCOW).date()!=day or at.second or at.microsecond
                or not at<=start<=now<end or end-start>timedelta(hours=2)
                or end.astimezone(r.MOSCOW).date()!=day):
            raise r.Conflict
        if (type(g["owner_id"]) is not int or g["owner_id"]!=r.owner()
                or type(g["chat_id"]) is not int or g["chat_id"]>=0
                or type(g["topic_id"]) is not int or g["topic_id"]<=1):
            raise r.Conflict
        r.revision(g["schedule_id"]);r.revision(g["revision"])
        if (type(g["evidence"]) is not dict or not g["evidence"] or not set(g["evidence"])<=set(r.KINDS)
                or any(type(v) is not str or not HEX.fullmatch(v) for v in g["evidence"].values())
                or len(set(g["evidence"].values()))!=len(g["evidence"])):
            raise r.Conflict
        return g,at
    except (ValueError,TypeError,KeyError):
        raise r.Conflict from None


def available(now):
    try:
        g,_=grant(now)
        return {"schedule_id":g["schedule_id"],"revision":g["revision"],"report_date":g["report_date"],
                "kinds":sorted(g["evidence"])}
    except r.Conflict:
        return None


def marked_png(png,at,observed):
    # Retain exact original rendered metrics/period. Explicitly label the
    # scheduled slot and actual source observation; never backdate a fresh scan.
    if type(png) is not bytes or len(png)>5_000_000:
        raise r.Conflict
    with Image.open(BytesIO(png)) as original:
        original.load()
        if original.format!="PNG" or not 800<=original.width<=2200 or original.height+original.width+110>9800:
            raise r.Conflict
        out=Image.new("RGB",(original.width,original.height+110),"#ffffff")
        out.paste(original.convert("RGB"),(0,110))
    draw=ImageDraw.Draw(out)
    draw.text((43,17),"Восстановленная сводка",font=image.font(32,True),fill="#20242c")
    original_at=at.astimezone(r.MOSCOW).strftime("%d.%m.%Y %H:%M")
    source_at=observed.astimezone(r.MOSCOW).strftime("%d.%m.%Y %H:%M")
    draw.text((43,64),f"По сроку {original_at} · данные на {source_at} МСК",font=image.font(24),fill="#68727e")
    buffer=BytesIO();out.save(buffer,format="PNG")
    content=buffer.getvalue()
    if len(content)>5_000_000:
        raise r.Conflict
    return content


def payload(cur,b,at,now,kind):
    # Lock exact source snapshot row while reading its payload; the ingestion
    # path locks/upserts the same parent before changing aggregate children.
    if kind=="ratings":
        cur.execute("""SELECT observed_at FROM wokker_yandex_ratings.snapshot
                        WHERE source='vendor' AND report_date=%s FOR SHARE NOWAIT""",(at.date(),))
    else:
        cur.execute("""SELECT observed_at FROM wokker_vendor_reviews.daily_snapshot_all
                        WHERE report_date=%s AND start_date=%s AND end_date=%s FOR SHARE NOWAIT""",
                    (at.date(),*r.period_for(b,at)))
    row=cur.fetchone()
    if not row:
        raise r.Conflict
    observed=row["observed_at"]
    if not (observed<=now and observed.astimezone(r.MOSCOW).date()==at.date()):
        raise r.Conflict
    if kind=="ratings" and observed<now-r.MAX_AGE:
        raise r.Conflict
    png=r.ready_payload(cur,b,at,now,kind)
    if png is None:
        raise r.Conflict
    return observed,marked_png(png,at,observed)


def context(cur,key,uid,body,now):
    g,at=grant(now)
    kind=body["kind"]
    if (uid!=g["owner_id"] or body["schedule_id"]!=g["schedule_id"]
            or body["revision"]!=g["revision"] or body["report_date"]!=g["report_date"]
            or kind not in g["evidence"]):
        raise r.Conflict
    r.actor(cur,key,uid);r.owner_current(cur,uid)
    b=r.schedule(cur,uid,g["schedule_id"],g["revision"],True)
    if (r.due(b,now)!=at or r.rating_sources(b)!=("vendor",)
            or (b["chat_id"],b["topic_id"])!=(g["chat_id"],g["topic_id"])):
        raise r.Conflict
    r.target_ok(cur,b["chat_id"],b["topic_id"])
    if not r.setting(cur,uid,True):
        raise r.Conflict
    identity=(g["schedule_id"],at.date(),at,kind)
    period=r.period_for(b,at) if kind=="overview" else (None,None)
    cur.execute("""SELECT revision,chat_id,topic_id,state,receipt,period_from,period_through
                    FROM wokker_yandex_ratings.dispatch
                    WHERE schedule_id=%s AND report_date=%s AND scheduled_at=%s AND kind=%s FOR SHARE NOWAIT""",identity)
    original=cur.fetchone()
    if (not original or original["state"]!="attempted" or original["receipt"] is not None
            or str(original["revision"])!=g["revision"]
            or (original["chat_id"],original["topic_id"])!=(g["chat_id"],g["topic_id"])
            or (original["period_from"],original["period_through"])!=period):
        raise r.Conflict
    cur.execute(f"""SELECT state,receipt,approval_hash FROM {TABLE}
                      WHERE schedule_id=%s AND report_date=%s AND scheduled_at=%s AND kind=%s""",identity)
    prior=cur.fetchone()
    # Existing terminal/unknown claim is shown even if source now stale.
    return g,b,at,identity,prior


def prepare(cur,g,b,at,kind,now):
    observed,png=payload(cur,b,at,now,kind)
    png_hash=hashlib.sha256(png).hexdigest()
    data={"grant":g,"kind":kind,"observed_at":observed.isoformat(),"png":png_hash}
    version=hashlib.sha256(json.dumps(data,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return observed,png,version,png_hash


def checked(body,preview):
    r.fields(body,("schedule_id","revision","report_date","kind") if preview else
             ("schedule_id","revision","report_date","kind","version","confirmed"))
    r.revision(body["schedule_id"]);r.revision(body["revision"])
    if (type(body["report_date"]) is not str or date.fromisoformat(body["report_date"]).isoformat()!=body["report_date"]
            or type(body["kind"]) is not str or body["kind"] not in r.KINDS):
        raise ValueError
    if not preview and (body["confirmed"] is not True or type(body["version"]) is not str or not HEX.fullmatch(body["version"])):
        raise ValueError


def action(key,uid,op,body):
    preview=op=="recovery_preview"
    if not preview and op!="recover_report":
        raise ValueError
    checked(body,preview)
    kind=body["kind"]
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        now=datetime.now(timezone.utc)
        g,b,at,identity,prior=context(cur,key,uid,body,now)
        if prior:
            if not preview:raise r.Conflict
            return {"available":False,"state":prior["state"]}
        observed,png,version,png_hash=prepare(cur,g,b,at,kind,now)
        if preview:
            return {"available":True,"state":"ready","version":version,"report_date":at.date().isoformat(),
                    "scheduled_at":at.isoformat(),"observed_at":observed.isoformat(),
                    "kind":kind,"image":base64.b64encode(png).decode("ascii")}
        if version!=body["version"]:
            raise r.Conflict
    client=r.api()
    r.private_topic(client,b["chat_id"])
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        r.locks(cur)
        now=datetime.now(timezone.utc)
        g,b,at,identity,prior=context(cur,key,uid,body,now)
        if prior:raise r.Conflict
        observed,png,version,png_hash=prepare(cur,g,b,at,kind,now)
        if version!=body["version"]:raise r.Conflict
        cur.execute(f"""INSERT INTO {TABLE}(schedule_id,report_date,scheduled_at,kind,revision,owner_id,
                      chat_id,topic_id,evidence_hash,approval_hash,png_hash,observed_at,claimed_at,state)
                      VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'attempted')
                      ON CONFLICT DO NOTHING RETURNING state""",
                    (*identity,g["revision"],uid,g["chat_id"],g["topic_id"],g["evidence"][kind],version,png_hash,observed,now))
        if not cur.fetchone():raise r.Conflict
    # This invocation alone owns the now committed claim. Lost commit ACK never
    # reaches finish. No later request may adopt it, regardless of state.
    deadline=monotonic()+10
    for delay in (0,0.25,0.75):
        if delay:
            if monotonic()+delay>=deadline:break
            sleep(delay)
        try:
            return finish(key,uid,body,identity,client,deadline)
        except r._PreSendRetry:
            continue
    raise r.Conflict


def finish(key,uid,body,identity,client,deadline):
    kind=body["kind"]
    with r.get_conn() as db,db.cursor(cursor_factory=RealDictCursor) as cur:
        r.set_short_lock_timeout(cur)
        try:
            now=datetime.now(timezone.utc)
            g,b,at,exact,prior=context(cur,key,uid,body,now)
            if exact!=identity or not prior or prior["state"]!="attempted" or prior["approval_hash"]!=body["version"]:
                raise r.Conflict
            observed,png,version,png_hash=prepare(cur,g,b,at,kind,now)
            if version!=body["version"] or monotonic()>=deadline:
                raise r.Conflict
            r.actor(cur,key,uid)
            # Guard again immediately before crossing the provider boundary.
            latest,_=grant(datetime.now(timezone.utc))
            if latest!=g or (kind=="ratings" and observed<datetime.now(timezone.utc)-r.MAX_AGE):
                raise r.Conflict
        except DatabaseError as exc:
            if getattr(exc,"pgcode",None) in r._PRE_SEND_RETRYABLE:
                raise r._PreSendRetry() from None
            raise
        # No advisory or module-wide locks during Telegram I/O; exact schedule
        # and source rows remain locked. Never retry anything below this line.
        state="unconfirmed";receipt=None
        try:
            receipt=r.send_photo(client,b["chat_id"],b["topic_id"],png)
            if type(receipt) is int and receipt>0:state="sent"
        except Exception:
            pass
        cur.execute(f"""UPDATE {TABLE} SET state=%s,receipt=%s
                        WHERE schedule_id=%s AND report_date=%s AND scheduled_at=%s AND kind=%s
                         AND approval_hash=%s AND state='attempted'""",
                    (state,receipt if state=="sent" else None,*identity,body["version"]))
        if cur.rowcount!=1:
            raise r.Conflict
    return {"state":state}
