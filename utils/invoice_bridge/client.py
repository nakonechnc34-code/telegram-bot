"""Outbound-only synthetic worker for the 0.9.0 standalone. No production transport."""
import base64
import hashlib
from functools import wraps
from http.client import HTTPConnection
from pathlib import Path
import re
import sqlite3
from uuid import UUID, uuid4

from .contract import BLANK, strict_json, SETS, FILES, BOUND, MODE, META, check, encode, identify, validate


class RemoteError(Exception):
    def __init__(self,status):
        self.status=status
        super().__init__("Учебный сервер не подтвердил операцию.")


def exact_reply(op,raw):
    obj=strict_json(raw)
    check(type(obj) is dict and obj.get("posted") is False and obj.get("fixture") is True)
    shared={"posted","fixture"}
    if op=="take":
        job=obj.get("job")
        if job is None:
            check(set(obj)==shared|{"job"})
        else:
            check(set(obj)==shared|{"job","images"})
            check_job(job)
            check(type(obj["images"]) is list and len(obj["images"])==len(SETS[job["sha256"]])
                  and all(type(x) is str and 0<len(x)<=66668 for x in obj["images"]))
    elif op=="received":
        check(set(obj)==shared|{"received"} and obj["received"] is True)
    elif op in ("review","status"):
        check(set(obj)==shared|{"receipt"})
        receipt=obj["receipt"]
        check((op=="status" and receipt is None) or
              (type(receipt) is str and re.fullmatch(r"[a-f0-9]{64}",receipt) is not None))
    else:
        raise ValueError("Неизвестный ответ учебного сервера.")
    return obj


class Loopback:
    """No DNS, cookies, proxies, redirects, externally supplied URLs or real tokens."""
    def __init__(self,port=8770):
        check(type(port) is int and 1024<=port<=65535)
        self.port=port

    def request(self,op,data):
        check(op in {"take","received","status","review"})
        con=HTTPConnection("127.0.0.1",self.port,timeout=6)
        try:
            con.request("POST","/_fixture_worker/invoices/"+op,encode(data),headers={
                "Content-Type":"application/json","Authorization":"Bearer "+"w"*43})
            res=con.getresponse()
            if res.status!=200:
                raise RemoteError(res.status)
            check(res.headers.get_content_type()=="application/json" and len(res.headers.get_all("Content-Type",[]))==1)
            # This fixed loopback aiohttp endpoint always returns a bounded
            # JSON Content-Length. Do not accept a valid-looking JSON prefix
            # of a truncated message, ambiguous length or chunked transfer.
            lengths=res.headers.get_all("Content-Length",[])
            check(len(lengths)==1 and re.fullmatch(r"[1-9][0-9]{0,5}",lengths[0]) is not None)
            expected=int(lengths[0])
            check(expected<=170000 and not res.headers.get_all("Transfer-Encoding",[])
                  and res.headers.get_all("Content-Encoding",[]) in ([],["identity"]))
            raw=res.read(expected+1)
            check(len(raw)==expected)
            return exact_reply(op,raw)
        finally:
            con.close()


def originals(job,folder):
    files=FILES[SETS[job["sha256"]]]
    images=[]
    for name in files:
        with (folder/name).open("rb") as f:
            images.append(f.read(50001))
    check(identify(images)==job["sha256"],"Изображение изменилось.")
    return images


def check_job(job):
    check(type(job) is dict and set(job)=={"job_id","lease","sha256","restaurant","linked"})
    check(job["restaurant"]==BOUND and type(job["linked"]) is bool and job["sha256"] in SETS)
    for k in ("job_id","lease"):
        check(type(job[k]) is str and str(UUID(job[k]))==job[k])


def check_draft(job,pages):
    check(type(pages) is list and len(pages)==len(SETS[job["sha256"]]))
    for p in pages:
        check(type(p) is dict and set(p)==set(META)|{"rows"} and type(p["rows"]) is list)
        check(all(type(p[k]) is str and len(p[k])<=150 and p[k].isprintable() for k in META))
        check(all(type(r) is list and len(r)==7 and
                  all(type(v) is str and len(v)<=150 and v.isprintable() for v in r) for r in p["rows"]))
    check(sum(len(p["rows"]) for p in pages)<=50)


EVENTS={
    "stored":"Принято на этом компьютере",
    "review":"Нужна ручная сверка",
    "uncertain":"Ожидается подтверждение сервера",
    "returned":"Сервер подтвердил сверку",
    "retake":"Запрошен новый снимок",
    "offline":"Нет связи. Проверьте учебный сервер и восстановите связь.",
    "denied":"Доступ не подтверждён. Сверьте права на точку.",
    "changed":"Изменился заказ, доступ или срок. Повторно получите задание.",
    "rejected":"Сервер отклонил данные. Сверьте оригинал.",
    "invalid":"Не удалось проверить данные. Обновите очередь.",
    "ocr":"WinRT не смог прочитать снимок. Проверьте оригинал.",
    "partial":"OCR не подтвердил все поля. Нужна ручная сверка.",
}


def observed(fn):
    @wraps(fn)
    def operation(self,*args,**kwargs):
        try:
            return fn(self,*args,**kwargs)
        except Exception as exc:
            code="invalid"
            if isinstance(exc,RemoteError):
                code={400:"rejected",401:"denied",403:"denied",409:"changed"}.get(exc.status,"offline")
            elif isinstance(exc,OSError):
                code="offline"
            self.store.record(code)
            raise
    return operation


class Store:
    """Each sealed row has a fresh revision. A second window cannot silently replace it."""
    def __init__(self,folder,protect,inspect=lambda:None):
        self.path=Path(folder)/"exchange.sqlite3"
        self.protect,self.inspect=protect,inspect
        self.inspect()
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, rev TEXT NOT NULL, data BLOB NOT NULL)")

            db.execute("CREATE TABLE IF NOT EXISTS events (at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, code TEXT NOT NULL)")

    @staticmethod
    def _record(db,code):
        check(code in EVENTS)
        db.execute("INSERT INTO events(code) VALUES(?)",(code,))
        db.execute("DELETE FROM events WHERE rowid NOT IN (SELECT rowid FROM events ORDER BY rowid DESC LIMIT 100)")

    def record(self,code):
        with self.db() as db:
            self._record(db,code)

    def events(self):
        with self.db() as db:
            rows=db.execute("SELECT at,code FROM events ORDER BY rowid DESC LIMIT 100").fetchall()
        check(all(code in EVENTS and re.fullmatch(r"[0-9-]{10} [0-9:]{8}",at) for at,code in rows))
        return rows

    def db(self):
        from contextlib import contextmanager
        @contextmanager
        def connection():
            self.inspect()
            db=sqlite3.connect(self.path,timeout=2)
            try:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("BEGIN IMMEDIATE")
                yield db
                db.commit()
            finally:
                db.close()
        return connection()

    def records(self):
        result=[]
        with self.db() as db:
            for did,rev,blob in db.execute("SELECT id,rev,data FROM jobs ORDER BY rowid DESC LIMIT 101"):
                check(len(result)<100 and type(blob) is bytes and 0<len(blob)<=400000)
                item=strict_json(self.protect(blob,True))
                check(set(item)=={"job","rev","phase","pages","schema","receipt"})
                check(item["schema"]==MODE and item["rev"]==rev and item["job"]["job_id"]==did)
                check_job(item["job"])
                check_draft(item["job"],item["pages"])
                check(item["phase"] in ("stored","review","uncertain","returned","retake"))
                check(item["receipt"] is None if item["phase"] in ("stored","review")
                      else re.fullmatch(r"[a-f0-9]{64}",item["receipt"]))
                result.append(item)
        return result

    def save(self,item,**updates):
        did=item["job"]["job_id"]
        saved={**item,**updates,"rev":uuid4().hex}
        check_job(saved["job"])
        check_draft(saved["job"],saved["pages"])
        raw=encode(saved)
        blob=self.protect(raw,False)
        check(type(blob) is bytes and 0<len(blob)<=400000 and blob!=raw and self.protect(blob,True)==raw)
        with self.db() as db:
            if item.get("rev") is None:
                check(db.execute("SELECT count(*) FROM jobs").fetchone()[0]<100,"В очереди уже 100 заданий.")
                db.execute("INSERT INTO jobs(id,rev,data) VALUES(?,?,?)",(did,saved["rev"],blob))
            else:
                changed=db.execute("UPDATE jobs SET rev=?,data=? WHERE id=? AND rev=?",
                                   (saved["rev"],blob,did,item["rev"]))
                check(changed.rowcount==1,"Запись изменилась. Перечитайте очередь.")
            if "phase" in updates or item.get("rev") is None:
                self._record(db,saved["phase"])
        return saved


def local_store():
    import photo_store
    root=photo_store.profile()/"Exchange092"
    root.mkdir(exist_ok=True)
    def inspect():
        photo_store._local(root)
        for suffix in ("","-journal","-wal","-shm"):
            p=root/("exchange.sqlite3"+suffix)
            if p.exists() or p.is_symlink():
                photo_store._plain(p)
    return Store(root,photo_store.protect,inspect)


def ref(item):
    return {k:item["job"][k] for k in ("job_id","lease","sha256")}


class Bridge:
    def __init__(self,store,transport,folder):
        self.store,self.transport,self.folder=store,transport,Path(folder)

    @observed
    def receive(self):
        reply=self.transport.request("take",{"mode":MODE})
        job=reply["job"]
        if job is None:
            return None
        check_job(job)
        check(type(reply["images"]) is list and 1<=len(reply["images"])<=3)
        images=[base64.b64decode(v,validate=True) for v in reply["images"]]
        check(identify(images)==job["sha256"] and images==originals(job,self.folder))
        item=next((x for x in self.store.records() if x["job"]["job_id"]==job["job_id"]),None)
        if item:
            check(item["phase"]=="stored" and all(job[k]==item["job"][k] for k in job if k!="lease"))
            if item["job"]!=job:
                item=self.store.save(item,job=job)
        else:
            item=self.store.save({"job":job,"pages":[dict(dict.fromkeys(META,""),rows=[]) for _ in images],
                                  "phase":"stored","schema":MODE,"receipt":None})
        return self._reconcile(item)

    def reconnect(self):
        totals={"review":0,"returned":0,"retake":0,"changed":0}
        for item in self.store.records():
            if item["phase"] not in ("stored","uncertain"):
                continue
            try:
                totals[self.reconcile(item)["phase"]]+=1
            except RemoteError as exc:
                if exc.status!=409:
                    raise
                totals["changed"]+=1
        return totals

    @observed
    def reconcile(self,item):
        return self._reconcile(item)

    def _reconcile(self,item):
        if item["phase"]=="stored":
            check(self.transport.request("received",ref(item)).get("received") is True)
            return self.store.save(item,phase="review")
        check(item["phase"]=="uncertain")
        receipt=self.transport.request("status",ref(item))["receipt"]
        if receipt is None:
            # No automatic repeat even when the previous response was lost.
            return self.store.save(item,phase="review",receipt=None)
        check(item["receipt"]==receipt)
        rescan=hashlib.sha256(encode(dict(ref(item),issue="unreadable"))).hexdigest()
        return self.store.save(item,phase="retake" if receipt==rescan else "returned")

    def retake(self,item,*,confirmed=False):
        check(item["phase"]=="review" and confirmed is True)
        return self._return(item,dict(ref(item),issue="unreadable"),"retake")

    def send(self,item,pages,*,approved=False,marks=()):
        check(item["phase"]=="review" and approved is True)
        check(tuple(marks)==tuple(encode(p) for p in pages),"Заново сверьте каждый лист.")
        originals(item["job"],self.folder)
        check(SETS[item["job"]["sha256"]]!=BLANK,"Нужен новый снимок.")
        validate(pages,SETS[item["job"]["sha256"]])
        body={**ref(item),"approved":True,"pages":pages}
        return self._return(item,body,"returned")

    @observed
    def _return(self,item,body,phase):
        digest=hashlib.sha256(encode(body)).hexdigest()
        pending=self.store.save(item,phase="uncertain",receipt=digest,pages=body.get("pages",item["pages"]))
        try:
            result=self.transport.request("review",body)
        except RemoteError as exc:
            if exc.status==400:
                self.store.save(pending,phase="review",receipt=None)
            raise
        check(result.get("receipt")==digest)
        return self.store.save(pending,phase=phase)
