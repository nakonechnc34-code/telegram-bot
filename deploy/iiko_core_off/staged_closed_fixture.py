"""OFF design proof: closed-date staged reads; intentionally no live transport.

The source revision/digests are independently supplied *fixture* facts.
The real provider has not been shown to expose a coherent cutoff/revision.
Nothing here may be used for today's live snapshot or publication.
"""
from datetime import datetime, date, time, timezone, timedelta
from pathlib import Path
import json
from decimal import Decimal
import os
import sqlite3
import stat
from unittest.mock import patch

from contract import need, exact, decode, digest, hexvalue, uid, utc
from qualifier import AUTH, META, OLAP
from scripts import check_iiko_sales_access as access
from utils import iiko_sales as sales
from utils.modular_iiko_kernel import CLOCK, Scope, _normalize
from utils.modular_iiko_collector import _convert, mapping_digest

NAMES=("metadata","revenue","hour","payment")
METHODS=(META,OLAP,OLAP,OLAP)
LIMITS=(2,600,60,1000)


def raw(obj):
    def default(value):
        need(type(value) is Decimal and value.is_finite())
        return {"$fixture_decimal":str(value)}
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False,default=default).encode()


def response_decode(b):
    def hook(obj):
        if "$fixture_decimal" in obj:
            exact(obj,"$fixture_decimal")
            value=Decimal(obj["$fixture_decimal"]);need(value.is_finite())
            return value
        return obj
    return json.loads(b,object_hook=hook)


def rows(attempts):
    need(type(attempts) in (tuple,list))
    result=sorted(tuple(a) for a in attempts)
    need(all(len(a)==7 and a[3]=="sales" and a[5:]==("complete",False)
             for a in result))
    need(len({a[1] for a in result})==len(result)==len({a[2] for a in result}))
    for a in result:
        for i in (0,1,2):uid(a[i])
    return result


class Plan:
    def __init__(self,custody_raw,custody_pin,grant_raw,grant_pin,*,fixture_only=False):
        need(fixture_only is True and {l.split(":")[0].strip() for l in
             open("/proc/net/dev") if ":" in l}=={"lo"})
        need(digest(custody_raw)==hexvalue(custody_pin) and digest(grant_raw)==hexvalue(grant_pin))
        c,g=decode(custody_raw),decode(grant_raw)
        need(c["format"]=="IDENTITY_CUSTODY_ONLY_QUALIFICATION_HOLD"
             and c["reason"]=="EXACT_977_PACING_INCOMPATIBLE" and tuple(c["limits"])==LIMITS)
        exact(g,"format custody_sha256 approval_id account revision mapping department card dates cutoff source_revision response_sha256 approved_at expires_at")
        need(g["format"]=="FIXTURE_ONLY_CLOSED_PAIR_GRANT" and g["custody_sha256"]==custody_pin)
        need(all(c[k]==g[k] for k in ("account","revision","mapping","department")))
        self.card=sales.RestaurantCard(**g["card"])
        need(self.card.restaurant_key.startswith("fixture_") and mapping_digest(self.card)==g["mapping"])
        self.scope=Scope(uid(g["account"]),uid(g["revision"]),self.card.restaurant_key,hexvalue(g["mapping"]))
        self.department=str(uid(g["department"]))
        self.prior=rows(c["attempts"])
        need(len(self.prior)==2 and all(a[0]==g["account"] for a in self.prior)
             and sorted(a[4] for a in self.prior)==sorted((AUTH,access.CHECKS[4][0])))
        self.days=tuple(date.fromisoformat(d) for d in g["dates"])
        need(len(self.days)==2 and self.days[1]-self.days[0]==timedelta(days=1))
        self.cut=utc(g["cutoff"])
        need(self.cut==datetime.combine(self.days[1]+timedelta(days=1),time.min,CLOCK).astimezone(timezone.utc))
        self.approved,self.expires=utc(g["approved_at"]),utc(g["expires_at"])
        need(self.cut<=self.approved<self.expires<=self.approved+timedelta(minutes=45))
        self.source=str(uid(g["source_revision"]))
        uid(g["approval_id"])
        exact(g["response_sha256"]," ".join(NAMES))
        self.digests={k:hexvalue(v) for k,v in g["response_sha256"].items()}
        self.pin=grant_pin
        self.custody_pin=custody_pin
        self._grant_raw,self._custody_raw=grant_raw,custody_raw
        self.current()

    def current(self):
        now=datetime.now(timezone.utc)
        need(digest(self._grant_raw)==self.pin and digest(self._custody_raw)==self.custody_pin)
        g,c=decode(self._grant_raw),decode(self._custody_raw)
        need(g["source_revision"]==self.source and g["response_sha256"]==self.digests
             and g["dates"]==[d.isoformat() for d in self.days]
             and utc(g["cutoff"])==self.cut and utc(g["approved_at"])==self.approved
             and utc(g["expires_at"])==self.expires and rows(c["attempts"])==self.prior
             and g["department"]==self.department and mapping_digest(self.card)==g["mapping"]
             and (str(self.scope.account),str(self.scope.revision),self.scope.mapping,self.scope.restaurant)==
                 (g["account"],g["revision"],g["mapping"],self.card.restaurant_key))
        need(self.approved<=now<self.expires and self.days[1]<now.astimezone(CLOCK).date())

    def query(self,index,metadata=None):
        if index==0:return {"reportType":"SALES"}
        cols=access.report_columns(metadata)
        by={c["name"]:c for c in cols}
        need(all(by.get(f,{}).get(action) is True for f,action in (
             (sales.DAY_FIELD,"canFilter"),(sales.DAY_FIELD,"canGroup"),
             (sales.DEPARTMENT_ID,"canFilter"),(sales.DEPARTMENT_ID,"canGroup"),
             (sales.NET_FIELD,"canAggregate"))))
        h=sales._group_by_labels(cols,{"час открытия","opening hour","hour of opening"})
        p=sales._group_by_labels(cols,{"тип оплаты","типы оплат","типы оплаты","способ оплаты",
                                     "payment type","payment types","payment method"})
        groups=[sales.DAY_FIELD,sales.DEPARTMENT_ID,h,p]
        need(h and p and len(set(groups+[sales.NET_FIELD]))==5)
        metrics=sales._receipt_fields(cols,set(groups+[sales.NET_FIELD]))
        need(set(metrics)=={"checks","discount"})
        aggregates=([sales.NET_FIELD],[sales.NET_FIELD,*metrics.values()],
                    [sales.NET_FIELD,metrics["checks"]])[index-1]
        return sales._sales_query(*self.days,{sales.DEPARTMENT_ID:self.department},
                                 groups[:-1] if index==2 else groups,aggregates)


class Journal:
    """Process-restart-safe local synthetic journal; no auth token persisted.
    A reserved/unknown stage is terminal HOLD, never replay/repaired here.
    """
    def __init__(self,path,plan):
        self.plan=plan
        path=Path(path)
        need(path.is_absolute() and path.resolve()==path and path.parent.is_dir())
        d=path.parent.stat()
        need(d.st_uid==os.getuid() and stat.S_IMODE(d.st_mode)==0o700)
        try:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY,0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        m=path.lstat()
        need(stat.S_ISREG(m.st_mode) and m.st_nlink==1 and m.st_uid==os.getuid()
             and stat.S_IMODE(m.st_mode)==0o600)
        self.db=sqlite3.connect(path,timeout=1,isolation_level=None)
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""CREATE TABLE IF NOT EXISTS manifest(pin TEXT PRIMARY KEY, custody TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS stage(i INTEGER PRIMARY KEY CHECK(i BETWEEN 0 AND 3),
            state TEXT NOT NULL CHECK(state IN ('reserved','complete')),
            query_sha TEXT NOT NULL, response BLOB, attempts BLOB);""")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            current=self.db.execute("SELECT pin,custody FROM manifest").fetchall()
            if not current:self.db.execute("INSERT INTO manifest VALUES(?,?)",(plan.pin,plan.custody_pin))
            else:need(current==[(plan.pin,plan.custody_pin)])
            self.db.commit()
        except BaseException:self.db.rollback();raise

    def close(self):self.db.close()

    def completed(self):
        values=self.db.execute("SELECT i,state,query_sha,response,attempts FROM stage ORDER BY i").fetchall()
        need([r[0] for r in values]==list(range(len(values))) and all(r[1]=="complete" for r in values))
        responses=[]; prior=list(self.plan.prior)
        for i,_,q,b,a in values:
            need(digest(b)==self.plan.digests[NAMES[i]])
            query=self.plan.query(i,responses[0] if responses else None)
            need(q==digest(raw(query)))
            added=rows(decode(a))
            need(len(added)==2 and sorted(x[4] for x in added)==sorted((AUTH,METHODS[i]))
                 and all(x[0]==str(self.plan.scope.account) for x in added))
            prior=rows(prior+added)
            responses.append(response_decode(b))
        return responses,prior

    def verify_gate(self,w,prior):
        need(tuple(w["limits"])==LIMITS and w["account"]==str(self.plan.scope.account)
             and w["revision"]==str(self.plan.scope.revision) and w["released"] is True
             and rows(w["attempts"])==prior)
        exact(w["ready"],"account auth dictionary metadata olap")
        need(all(type(v) is bool for v in w["ready"].values()))

    def step(self,index,witness,execute):
        self.plan.current()
        need(type(index) is int and 0<=index<4)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            responses,prior=self.completed()
            w=witness();self.verify_gate(w,prior)
            if index<len(responses):
                self.db.rollback();return "COMPLETE_NOOP"
            need(index==len(responses))
            if not all(w["ready"][k] for k in ("account","auth","metadata" if index==0 else "olap")):
                self.db.rollback();return "WAIT_GATE_NO_CALL"
            query=self.plan.query(index,responses[0] if responses else None)
            qpin=digest(raw(query))
            self.db.execute("INSERT INTO stage(i,state,query_sha) VALUES(?, 'reserved', ?)",(index,qpin))
            self.db.commit()
        except BaseException:self.db.rollback();raise
        # The injected transport exists ONLY in the closed fixture test.
        # Any failure after durable reservation is terminal recapture HOLD.
        result=execute(index,query)
        exact(result,"source_revision cutoff response")
        need(result["source_revision"]==self.plan.source and utc(result["cutoff"])==self.plan.cut)
        payload=raw(result["response"])
        need(0<len(payload)<=600000 and digest(payload)==self.plan.digests[NAMES[index]])
        self.plan.current()
        after=witness()
        total=rows(after["attempts"])
        need(set(prior).issubset(total))
        added=sorted(set(total)-set(prior))
        need(len(added)==2 and sorted(a[4] for a in added)==sorted((AUTH,METHODS[index]))
             and all(a[0]==str(self.plan.scope.account) for a in added))
        self.verify_gate(after,rows(prior+added))
        self.db.execute("BEGIN IMMEDIATE")
        try:
            cur=self.db.execute("UPDATE stage SET state='complete',response=?,attempts=? WHERE i=? AND state='reserved' AND query_sha=?",
                                (payload,raw(added),index,qpin))
            need(cur.rowcount==1)
            self.db.commit()
        except BaseException:self.db.rollback();raise
        return "STAGE_COMPLETE_NO_PUBLICATION"

    def final(self,witness):
        self.plan.current()
        responses,prior=self.completed()
        need(len(responses)==4)
        self.verify_gate(witness(),prior)
        plan=self.plan
        # Fixture replay of the actual existing parser with NO network.
        # The synthetic identity stub is not evidence about the real provider.
        token="fixture-offline-replay"
        count=0
        def replay(_opener,idx,payload,tok=None,**_):
            nonlocal count
            expected=(0,4,2,3,3,3)
            need(count<len(expected) and idx==expected[count])
            i=count;count+=1
            if i==0:
                need(payload=={"appId":"fixture-replay","clientSecret":"fixture-replay","apiKey":"fixture-replay"} and tok is None)
                return {"token":token}
            need(tok==token)
            if i==1:
                need(payload=={})
                return [{"children":[{"type":"DEPARTMENT","name":plan.card.name,
                                     "code":plan.card.code,"iikoUid":plan.department}]}]
            need(payload==plan.query(i-2,responses[0] if i>2 else None))
            return responses[i-2]
        with patch.object(access,"iiko_request",replay),patch.object(access,"credentials",lambda **_:{"appId":"fixture-replay","clientSecret":"fixture-replay","apiKey":"fixture-replay"}),\
             patch.object(access,"_manual_fields_cache",None):
            result=sales.fetch_card_sales_range(plan.card,*plan.days,opener=object(),
                     with_metrics=True,with_channel_checks=True,stop_on_throttle=True,combined_channel_report=False)
        need(count==6)
        obs=_convert(plan.scope,plan.days,result)
        days={}
        for d in plan.days:
            need(all(all(r[k] is not None for k in ("hour_checks","hour_discount","payment_checks")) for r in obs.rows[d]))
            payload,sha=_normalize(obs.rows[d]);days[d.isoformat()]={"rows":json.loads(payload),"sha256":sha}
        return {"format":"FIXTURE_CLOSED_PAIR_NOT_PUBLISHED","grant_sha256":plan.pin,
                "custody_sha256":plan.custody_pin,"source_revision":plan.source,"cutoff":plan.cut.isoformat(),
                "account":str(plan.scope.account),"revision":str(plan.scope.revision),"mapping":plan.scope.mapping,
                "department":plan.department,"attempt_ids":[x[1] for x in prior],"days":days}


if __name__=="__main__":
    print("STAGED_CLOSED_FIXTURE_OFF_NO_PROVIDER_NO_DATABASE")
