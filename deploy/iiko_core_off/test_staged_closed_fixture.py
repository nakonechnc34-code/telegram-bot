"""PG17 actual admission + local TLS fixture, staged closed-pair proof only."""
from datetime import datetime, timezone, timedelta, time
from decimal import Decimal
import json
import os
import shutil
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

import test_identity_only as t
import identity_handoff
import identity_only as identity
import qualifier
from contract import digest, UnixStore, need
from utils import iiko_shared_admission as admission
from utils.modular_iiko_kernel import CLOCK
from scripts import check_iiko_sales_access as access

import staged_closed_fixture as staged

old=t.q.old


class StageBoundary(qualifier.Boundary):
    def __init__(self,arm,store,values,path,query):
        super().__init__(arm,store,values)
        self.paths=(qualifier.AUTH,path);self.query=query

    def validate(self,path,payload,token):
        self.arm.current()
        need(not self.failed and self.calls<2 and self.paths[self.calls]==path)
        if self.calls==0:need(token is None and payload==self.values)
        else:
            admission._bind_token(token,self.token_scope)
            need(payload==self.query)


class Staged(t.Identity):
    def custody(self,arm,sha):
        out=self.root/"custody";out.mkdir(mode=0o700)
        now=datetime.now(timezone.utc)
        common=dict(account=self.account,revision=self.revision,checked_at=now.isoformat(),
                    expires_at=(now+timedelta(minutes=4)).isoformat())
        meta=(arm.socket_dir/f".s.PGSQL.{arm.port}").lstat()
        gate=dict(common,database=identity.DB,database_oid=arm.db_oid,socket_dir=str(arm.socket_dir),
                  port=arm.port,device=meta.st_dev,inode=meta.st_ino,owner_uid=meta.st_uid,
                  dedicated_cluster=True,peer_only=True,no_tcp=True,same_durable_storage_verified=True,
                  evidence_sha256="a"*64)
        custody=dict(common,original_arm_sha256=arm.pin,identity_sha256=sha,
                     original_final_marker_verified=True,durable_run_custody_verified=True,
                     evidence_sha256="b"*64)
        m=dict(version=1,mode="identity_handoff_readonly",expires_at=common["expires_at"],
               old_arm=dict(path=str(arm.path),sha256=arm.pin),
               identity=dict(path=str(self.state/"identity.json"),sha256=sha),
               gate=t.write(self.root/"staged-gate.json",gate),
               custody=t.write(self.root/"staged-custody.json",custody),output_dir=str(out))
        order=t.write(self.root/"staged-order.json",m)
        pin=identity_handoff.capture(identity_handoff.load(order["path"],order["sha256"]))
        return (out/"custody.json").read_bytes(),pin

    def grant(self,custody,pin,*,today=False,wrong=False):
        now=datetime.now(timezone.utc)
        close=now.astimezone(CLOCK).date()-timedelta(days=0 if today else 1)
        dates=(close-timedelta(days=1),close)
        fixture_views=[old.COLUMNS]
        # Independent exact frozen synthetic source corpus, not derived from
        # queried rows. Digest covers all three report projections.
        for phase in ("revenue","hour","payment"):
            data=[]
            for d in dates:
                base={old.DAY:d.isoformat(),old.DID:t.DEPT,old.HOUR:12}
                if phase=="hour":
                    data.append(dict(base,**{old.NET:Decimal("123.4"),old.CHECKS:3,
                                             old.DISCOUNT:Decimal("4.5")}))
                else:
                    for m,a,c in (("Synthetic cash",Decimal("103.4"),2),("Synthetic card",20,1)):
                        record=dict(base,**{old.PAY:m,old.NET:a})
                        if phase=="payment":record[old.CHECKS]=c
                        data.append(record)
            fixture_views.append({"data":data})
        common=json.loads(custody)
        grant=dict(format="FIXTURE_ONLY_CLOSED_PAIR_GRANT",custody_sha256=pin,approval_id=str(uuid4()),
                   **{k:common[k] for k in ("account","revision","mapping","department")},
                   card=dict(restaurant_key=self.card.restaurant_key,name=self.card.name,code=self.card.code),
                   dates=[d.isoformat() for d in dates],
                   cutoff=datetime.combine(close+timedelta(days=1),time.min,CLOCK).astimezone(timezone.utc).isoformat(),
                   source_revision=str(uuid4()),approved_at=now.isoformat(),expires_at=(now+timedelta(minutes=40)).isoformat(),
                   response_sha256={k:digest(staged.raw(v)) for k,v in zip(staged.NAMES,fixture_views)})
        if wrong:grant["response_sha256"]["metadata"]="0"*64
        raw=staged.raw(grant)
        return staged.Plan(custody,pin,raw,digest(raw),fixture_only=True)

    def witness(self):
        account=t.query("SELECT account::text,revision::text,active AND NOT held AND owner IS NULL AND request IS NULL AND lease_until IS NULL,account_seconds,bucket_seconds,lease_seconds,ledger_limit,not_before<=clock_timestamp() FROM "+t.Q+"account")
        assert len(account)==1
        a,r,released,asec,bsec,lease,cap,ready=account[0]
        methods=t.query("SELECT bucket,not_before<=clock_timestamp() FROM "+t.Q+"method ORDER BY bucket")
        attempts=t.query("SELECT account::text,request::text,owner::text,lane,method,state,limited_recorded FROM "+t.Q+"attempt")
        return dict(account=a,revision=r,released=released,limits=(asec,bsec,lease,cap),
                    ready=dict(account=ready,**dict(methods)),attempts=attempts)

    def mature_fixture(self):
        # ONLY disposable synthetic PG fixture: move deadline into the past
        # to represent elapsed time. The real 600s limits, request IDs and all
        # attempt states remain unchanged. No production path implements this.
        t.query("UPDATE "+t.Q+"account SET not_before=clock_timestamp()-interval '1 second'")
        t.query("UPDATE "+t.Q+"method SET not_before=clock_timestamp()-interval '1 second'")
        self.assertEqual(self.witness()["limits"],(2,600,60,1000))

    def execute(self,arm,plan,store,index,query):
        path=staged.METHODS[index]
        b=StageBoundary(arm,store,dict(t.VALUES),path,query)
        try:
            with patch.object(qualifier,"PATHS",b.paths),qualifier.local_admission(b):
                token=access.report_token(access.iiko_request(b,0,dict(t.VALUES),timeout=15))
                response=access.iiko_request(b,2 if index==0 else 3,query,token,timeout=15)
                need(b.calls==2 and not b.failed)
                return dict(source_revision=plan.source,cutoff=plan.cut.isoformat(),response=response)
        finally:
            admission._TOKENS.clear();b.values.clear()

    def test_staged_closed_pair_restart_and_pacing(self):
        arm=identity.load(*self.arm())
        with t.local_provider(self.cert,self.key) as p:
            sha=identity.qualify(arm,dict(t.VALUES))
            custody,pin=self.custody(arm,sha)
            with self.assertRaises(Exception):self.grant(custody,pin,today=True)
            plan=self.grant(custody,pin)
            path=self.root/"journal.sqlite"
            j=staged.Journal(path,plan)
            store=UnixStore(arm)
            def step(i,q):return self.execute(arm,plan,store,i,q)
            with store.batch():
                self.assertEqual(j.step(0,self.witness,step),"WAIT_GATE_NO_CALL")
            self.assertEqual(p.calls,list(identity.PATHS))
            self.mature_fixture()
            for i in range(4):
                if i:
                    with store.batch():
                        self.assertEqual(j.step(i,self.witness,step),"WAIT_GATE_NO_CALL")
                    self.mature_fixture()
                with store.batch():
                    self.assertEqual(j.step(i,self.witness,step),"STAGE_COMPLETE_NO_PUBLICATION")
                j.close()
                if i==0:
                    # Actual second OS process checks the persistent journal.
                    # No callback may run for an already completed phase.
                    pid=os.fork()
                    if pid==0:
                        try:
                            child=staged.Journal(path,plan)
                            with store.batch():
                                need(child.step(0,self.witness,lambda *_: (_ for _ in ()).throw(AssertionError("replay")))=="COMPLETE_NOOP")
                            child.close()
                        except BaseException:os._exit(73)
                        os._exit(0)
                    self.assertEqual(os.waitpid(pid,0)[1],0)
                j=staged.Journal(path,plan)
                with store.batch():
                    self.assertEqual(j.step(i,self.witness,step),"COMPLETE_NOOP")
            final=j.final(self.witness)
            self.assertEqual(final["format"],"FIXTURE_CLOSED_PAIR_NOT_PUBLISHED")
            self.assertEqual(len(final["attempt_ids"]),10)
            self.assertEqual(len(final["days"]),2)
            for day in final["days"].values():
                self.assertEqual(sum(Decimal(r["amount"]) for r in day["rows"]),Decimal("123.4"))
                self.assertEqual(sum(r["payment_checks"] for r in day["rows"]),3)
            j.close()
            # Synthetic contradictory views even with independently matching
            # fixture pins: offline original parser must refuse.
            badpath=self.root/"contradictory.sqlite"
            shutil.copyfile(path,badpath);badpath.chmod(0o600)
            g=json.loads(plan._grant_raw)
            g["approval_id"]=str(uuid4())
            import sqlite3
            db=sqlite3.connect(badpath)
            try:
                payload=staged.response_decode(db.execute("SELECT response FROM stage WHERE i=2").fetchone()[0])
                payload["data"][0][old.NET]=Decimal("999")
                badraw=staged.raw(payload)
                g["response_sha256"]["hour"]=digest(badraw)
                raw=staged.raw(g);badpin=digest(raw)
                db.execute("UPDATE manifest SET pin=?",(badpin,))
                db.execute("UPDATE stage SET response=? WHERE i=2",(badraw,))
                db.commit()
            finally:db.close()
            wrong=staged.Plan(custody,pin,raw,badpin,fixture_only=True)
            j=staged.Journal(badpath,wrong)
            with self.assertRaises(Exception):j.final(self.witness)
            j.close()
            self.assertFalse(any(v.encode() in path.read_bytes() for v in t.VALUES.values()))
            self.assertNotIn(b"fixture-token",path.read_bytes())
            self.assertEqual(p.calls,list(identity.PATHS)+[qualifier.AUTH,qualifier.META]+[qualifier.AUTH,qualifier.OLAP]*3)
            self.assertFalse(p.bad_request)
            self.assertFalse((self.state/"candidate.json").exists())
            print("CLOSED_PAIR_STAGED_PARITY_10_DURABLE_ATTEMPTS_0_REPLAY_600S_GUARD_OK")

    def test_staged_rejects_mismatched_response_and_never_resends(self):
        arm=identity.load(*self.arm())
        with t.local_provider(self.cert,self.key) as p:
            sha=identity.qualify(arm,dict(t.VALUES))
            custody,pin=self.custody(arm,sha)
            plan=self.grant(custody,pin,wrong=True)
            path=self.root/"unknown.sqlite"
            self.mature_fixture()
            store=UnixStore(arm)
            j=staged.Journal(path,plan)
            def step(i,q):return self.execute(arm,plan,store,i,q)
            with store.batch(),self.assertRaises(Exception):j.step(0,self.witness,step)
            j.close()
            before=self.witness()["attempts"]
            j=staged.Journal(path,plan)
            self.mature_fixture()
            with store.batch(),self.assertRaises(Exception):j.step(0,self.witness,step)
            with self.assertRaises(Exception):j.final(self.witness)
            j.close()
            self.assertEqual(self.witness()["attempts"],before)
            self.assertEqual(p.calls,list(identity.PATHS)+[qualifier.AUTH,qualifier.META])
            self.assertFalse((self.state/"candidate.json").exists())
            print("UNKNOWN_STAGE_REOPEN_HOLD_NO_RESEND")


if __name__=="__main__":
    unittest.main()
