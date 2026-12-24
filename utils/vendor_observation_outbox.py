"""Durable queue for visible Vendor order observations, NOT verified review IDs.

No network, provider login, production credential or Telegram transport here.
A trusted caller must revalidate operator/provider permission and the current
owner-bound destination before each transport call. No automatic retries.
"""
import html
import re
import sqlite3
import unicodedata
from datetime import datetime,timedelta
from . import yandex_collector_contract as c
from .yandex_ui_poll import vendor_all_order_window

class ObservationError(ValueError): pass

def _time(v):
    if not isinstance(v,datetime) or v.tzinfo is None:raise ObservationError("invalid_time")
    return v.isoformat()

class ObservationOutbox:
    def __init__(self,path,mapping,names,key,binding):
        c.manifest_keys(mapping)
        if (type(names) is not dict or set(names)!=set(mapping) or
            any(type(n) is not str or not n.strip() or len(n)>100 or not n.isprintable() for n in names.values())
            or type(key) is not bytes or len(key)!=32 or not isinstance(binding,str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]{16,128}",binding)):
            raise ObservationError("invalid_config")
        self.mapping=dict(mapping);self.names=dict(names);self.key=key;self.binding=binding
        self.db=sqlite3.connect(path,timeout=5,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS meta(singleton INTEGER PRIMARY KEY CHECK(singleton=1),
          scope TEXT NOT NULL, binding TEXT NOT NULL, day TEXT NOT NULL, observed TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY, restaurant TEXT NOT NULL,
          rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5), day TEXT NOT NULL,
          visible INTEGER NOT NULL CHECK(visible IN(0,1)));
        CREATE TABLE IF NOT EXISTS queue(id TEXT PRIMARY KEY REFERENCES seen(id),
          restaurant TEXT NOT NULL, rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
          order_number TEXT, found_at TEXT NOT NULL,
          state TEXT NOT NULL CHECK(state IN('pending','attempted','sent','unconfirmed','suppressed')),
          receipt INTEGER);
        """)
        self.db.execute("PRAGMA foreign_keys=ON")

    def close(self):self.db.close()

    def accept(self,observation,now):
        snapshot=vendor_all_order_window(self.mapping,observation,now,self.key)
        rows=snapshot["order_observations"]
        if any(v[2] is None for v in rows.values()):raise ObservationError("rating_unverified")
        observed=snapshot["observed_at"]
        day=snapshot["window"][1]
        orders={}
        for r in observation["rows"]:
            ident=c.stable_hash(self.key,"vendor",r["source_key"],"all-order-observation:"+r["visible_order_number"])
            orders[ident]=r["visible_order_number"]
        if set(orders)!=set(rows):raise ObservationError("identity_mismatch")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            meta=self.db.execute("SELECT * FROM meta WHERE singleton=1").fetchone()
            if meta and (meta["scope"]!=snapshot["scope"] or meta["binding"]!=self.binding):
                raise ObservationError("scope_or_destination_changed")
            if meta and observed<=datetime.fromisoformat(meta["observed"]):
                raise ObservationError("stale_observation")
            baseline=not meta or meta["day"]!=day
            prior={r["id"]:r for r in self.db.execute("SELECT * FROM seen")}
            if len(set(prior)|set(rows))>2000:raise ObservationError("retention_capacity")
            if baseline:
                self.db.execute("UPDATE queue SET state='suppressed',order_number=NULL WHERE state='pending'")
            self.db.execute("UPDATE seen SET visible=0")
            count=0
            for ident,(restaurant,group,rating) in rows.items():
                previous=prior.get(ident)
                if previous is None:
                    self.db.execute("INSERT INTO seen VALUES(?,?,?,?,1)",(ident,restaurant,rating,group))
                    # Yesterday-group discoveries are not treated as fresh,
                    # and no historical items are queued on a silent baseline.
                    if not baseline and group==day:
                        self.db.execute("INSERT INTO queue VALUES(?,?,?,?,?,'pending',NULL)",
                                        (ident,restaurant,rating,orders[ident],_time(observed)))
                        count+=1
                else:
                    if (previous["restaurant"],previous["rating"],previous["day"])!=(restaurant,rating,group):
                        self.db.execute("UPDATE queue SET state='suppressed',order_number=NULL WHERE id=? AND state='pending'",(ident,))
                    self.db.execute("UPDATE seen SET restaurant=?,rating=?,day=?,visible=1 WHERE id=?",
                                    (restaurant,rating,group,ident))
            # Disappearance never causes a new event on reappearance.
            self.db.execute("""UPDATE queue SET state='suppressed',order_number=NULL WHERE state='pending'
               AND id IN(SELECT id FROM seen WHERE visible=0)""")
            self.db.execute("""INSERT INTO meta VALUES(1,?,?,?,?) ON CONFLICT(singleton) DO UPDATE SET
               day=excluded.day,observed=excluded.observed""",(snapshot["scope"],self.binding,day,_time(observed)))
            self.db.commit()
            return {"baseline":baseline,"new_order_observations_queued":count,"visible":len(rows)}
        except Exception:
            self.db.rollback();raise

    def dispatch_one(self,now,authorize,deliver):
        """One irreversible attempt max; authorize must return the exact binding.

        This interface does not carry provider/Telegram credentials. The server
        adapter must check current owner permissions, source policy, flags and
        verified topic at call time. No callable transport is configured here.
        """
        _time(now)
        if not callable(authorize) or not callable(deliver) or authorize()!=self.binding:
            raise ObservationError("destination_not_authorized")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            meta=self.db.execute("SELECT * FROM meta WHERE singleton=1").fetchone()
            if not meta or meta["binding"]!=self.binding:raise ObservationError("destination_not_authorized")
            seen=datetime.fromisoformat(meta["observed"])
            if not now-timedelta(minutes=10)<=seen<=now+timedelta(seconds=30):
                raise ObservationError("source_not_fresh")
            row=self.db.execute("""SELECT q.* FROM queue q JOIN seen s ON s.id=q.id
                WHERE q.state='pending' AND s.visible=1 ORDER BY q.found_at,q.id LIMIT 1""").fetchone()
            if not row:
                self.db.commit();return "empty"
            if datetime.fromisoformat(row["found_at"])<now-timedelta(hours=24):
                self.db.execute("UPDATE queue SET state='suppressed',order_number=NULL WHERE id=?",(row["id"],))
                self.db.commit();return "suppressed"
            # Persist the attempt BEFORE transport. There is deliberately no
            # path that retries attempted/unconfirmed entries after restart.
            self.db.execute("UPDATE queue SET state='attempted',order_number=NULL WHERE id=? AND state='pending'",(row["id"],))
            self.db.commit()
        except Exception:
            self.db.rollback();raise
        try:
            if authorize()!=self.binding:raise ObservationError("destination_changed")
            current=self.db.execute("SELECT * FROM meta WHERE singleton=1").fetchone()
            visible=self.db.execute("SELECT * FROM seen WHERE id=?",(row["id"],)).fetchone()
            if (not current or current["observed"]!=meta["observed"] or current["binding"]!=self.binding
                or not visible or visible["visible"]!=1 or visible["rating"]!=row["rating"]):
                raise ObservationError("source_changed_before_delivery")
            receipt=deliver(self.binding,render(row,self.names[row["restaurant"]]))
            state="sent" if type(receipt) is int and receipt>0 else "unconfirmed"
        except Exception:
            receipt=None;state="unconfirmed"
        self.db.execute("UPDATE queue SET state=?,receipt=? WHERE id=? AND state='attempted'",
                        (state,receipt if state=="sent" else None,row["id"]))
        return state

def clean_comment(value):
    """Bound and redact likely contact details; never persist the guest text."""
    if value is None:return None
    if type(value) is not str or len(value)>8000:raise ValueError("invalid_comment")
    value="".join(ch if ch in "\n\t" or not unicodedata.category(ch).startswith("C") else " " for ch in value)
    value=re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-zа-я]{2,}\b","[контакт скрыт]",value)
    value=re.sub(r"(?i)(?:https?://|www\.)\S+","[ссылка скрыта]",value)
    value=re.sub(r"(?<!\w)@[A-Za-z0-9_]{3,}","[контакт скрыт]",value)
    value=re.sub(r"(?<!\d)(?:\+?\d[\s().-]*){10,15}(?!\d)","[номер скрыт]",value)
    value=value.strip()
    if not value:return None
    return value if len(value)<=1200 else value[:1200].rstrip()+"…"

def render(row,name,comment=None):
    rating=row["rating"]
    heading="🔴 Жалоба" if rating<=3 else ("🟡 Отзыв" if rating==4 else "🟢 Хороший отзыв")
    message=(f"<b>{heading}</b> · оценка по заказу\n<b>{html.escape(name)}</b>\n"
             + "⭐"*rating+f" {rating}/5\nИсточник: Яндекс Vendor (Еда / Delivery)")
    order=row["order_number"]
    if isinstance(order,str) and re.fullmatch(r"[0-9]{6}-[0-9]{7}",order):
        message+="\nЗаказ № "+order
    if comment:
        message+="\n\n<b>Комментарий гостя:</b>\n"+html.escape(comment)
    return message
