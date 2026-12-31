"""Read-only custody of a completed identity-only run; no source or publisher.

Independent review of the original final marker and durable storage is
required. Capturing a ledger after the fact alone cannot attest the run.
This module is deliberately NOT a qualification continuation executor.
"""
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import stat
import sys

from contract import (need, private, decode, digest, exact, ref, fresh, hexvalue,
                      uid, utc, absolute, UnixStore, DB, PATHS)
import identity_only as identity
import qualifier
from utils import iiko_sales
from utils.modular_iiko_collector import mapping_digest
from utils.modular_iiko_kernel import Scope


@dataclass(frozen=True)
class Review:
    path: Path
    pin: str
    scope: Scope
    fingerprint: str
    socket_dir: Path
    port: int
    db_oid: int
    limits: tuple
    state_dir: Path
    old_arm_pin: str
    identity_pin: str
    department: str
    observed: datetime

    def current(self):
        need(load(self.path,self.pin)==self)


def load(path,pin):
    now=datetime.now(timezone.utc)
    m=decode(private(path,pin))
    exact(m,"version mode expires_at old_arm identity gate custody output_dir")
    need(m["version"]==1 and m["mode"]=="identity_handoff_readonly")
    expires=utc(m["expires_at"])
    need(now<expires<=now+timedelta(minutes=10))
    # Historical evidence: do not renew, re-arm or pretend its old socket
    # still exists after the dedicated cluster was stopped.
    old=ref(m,"old_arm")
    exact(old,"version mode account revision card expires_at cutover authority provider gate consent binding state_dir")
    need(old["version"]==1 and old["mode"]=="single_point_identity_only")
    oldpin=m["old_arm"]["sha256"]
    proof=ref(m,"identity")
    ip=m["identity"]["sha256"]
    exact(proof,"format arm_sha256 account revision mapping department observed_at")
    account,revision=uid(old["account"]),uid(old["revision"])
    c=old["card"]; exact(c,"key name code digest")
    card=iiko_sales.RestaurantCard(c["key"],c["name"],c["code"])
    scope=Scope(account,revision,card.restaurant_key,mapping_digest(card))
    need(scope.mapping==hexvalue(c["digest"]))
    observed=utc(proof["observed_at"])
    need(proof["format"]=="IDENTITY_ONLY_NOT_PUBLISHED" and proof["arm_sha256"]==oldpin
         and (proof["account"],proof["revision"],proof["mapping"])==(str(account),str(revision),scope.mapping)
         and observed<=now and observed<utc(old["expires_at"]))
    department=str(uid(proof["department"]))
    common="checked_at expires_at account revision"
    old_records={k:ref(old,k) for k in ("cutover","authority","provider","gate","consent")}
    for d in old_records.values():
        need(d["account"]==str(account) and d["revision"]==str(revision))
        # Verify historical issuance window as of the identity observation,
        # not as authorization to use an expired manifest today.
        fresh(d,observed,utc(old["expires_at"]))
    a,p,g,cons=[old_records[k] for k in ("authority","provider","gate","consent")]
    need(a["mapping"]==scope.mapping and a["identity_scope_verified"] is True
         and p["exact_paths"]==list(identity.PATHS) and p["max_calls"]==2
         and tuple(p[k] for k in ("account_seconds","bucket_seconds","lease_seconds","ledger_limit"))==identity.LIMITS
         and cons["two_call_residual_risk_accepted"] is True
         and all(cons[k+"_sha"]==old[k]["sha256"] for k in ("cutover","authority","provider","gate")))
    fp=hexvalue(a["credential_fingerprint"])
    # Separate independent current receipt: same durable storage (not just
    # same database name), current socket, final original marker reviewed.
    gate,cust=ref(m,"gate"),ref(m,"custody")
    exact(gate,common+" database database_oid socket_dir port device inode owner_uid dedicated_cluster peer_only no_tcp same_durable_storage_verified evidence_sha256")
    exact(cust,common+" original_arm_sha256 identity_sha256 original_final_marker_verified durable_run_custody_verified evidence_sha256")
    for d in (gate,cust):
        need(d["account"]==str(account) and d["revision"]==str(revision))
        fresh(d,now,expires)
        hexvalue(d["evidence_sha256"])
    need(all(gate[k] is True for k in ("dedicated_cluster","peer_only","no_tcp","same_durable_storage_verified"))
         and all(cust[k] is True for k in ("original_final_marker_verified","durable_run_custody_verified"))
         and cust["original_arm_sha256"]==oldpin and cust["identity_sha256"]==ip
         and gate["database"]==g["database"]==DB
         and type(gate["database_oid"]) is int and gate["database_oid"]==g["database_oid"]>0
         and type(gate["port"]) is int and gate["port"]==g["port"] and 1024<=gate["port"]<=65535)
    sd=absolute(gate["socket_dir"])
    meta=(sd/f".s.PGSQL.{gate['port']}").lstat()
    need(stat.S_ISSOCK(meta.st_mode) and (meta.st_dev,meta.st_ino,meta.st_uid)==
         (gate["device"],gate["inode"],gate["owner_uid"]))
    return Review(absolute(str(path)),hexvalue(pin),scope,fp,sd,gate["port"],gate["database_oid"],
                  identity.LIMITS,absolute(m["output_dir"]),oldpin,ip,department,observed)


def capture(review):
    qualifier.check_env(); qualifier.secure_local(review); review.current()
    need(not any(review.state_dir.iterdir()))
    store=UnixStore(review)
    # No batch claim, no GateCore, no provider and no update to the ledger.
    conn=store._connect()
    try:
        conn.set_session(readonly=True,isolation_level="REPEATABLE READ")
        with conn,conn.cursor() as cur:
            store.verify(cur,False)
            cur.execute("SHOW transaction_read_only")
            need(cur.fetchone()==("on",))
            cur.execute("SELECT active,owner IS NULL,request IS NULL,lease_until IS NULL,held,observed_at,not_before FROM wokker_iiko_admission.account")
            rows=cur.fetchall()
            need(len(rows)==1 and rows[0][:5]==(True,True,True,True,False))
            observed,not_before=rows[0][5:]
            need(timedelta(0)<=review.observed-observed<=timedelta(seconds=90))
            cur.execute("""SELECT account::text,request::text,owner::text,lane,method,state,limited_recorded
                    FROM wokker_iiko_admission.attempt ORDER BY method,request""")
            attempts=cur.fetchall()
            need(len(attempts)==2 and len({r[1] for r in attempts})==2 and len({r[2] for r in attempts})==2
                 and [r[4] for r in attempts]==sorted(identity.PATHS))
            for r in attempts:
                need(r[0]==str(review.scope.account) and r[3]=="sales" and r[5:]==("complete",False))
                uid(r[1]);uid(r[2])
            cur.execute("SELECT account::text,bucket,not_before FROM wokker_iiko_admission.method ORDER BY bucket")
            methods=cur.fetchall()
            need([r[1] for r in methods]==["auth","dictionary","metadata","olap"]
                 and all(r[0]==str(review.scope.account) for r in methods))
            # Existing durable 600-second bucket requires >=1200 seconds for
            # three OLAP calls alone; exact #977 budget is <70s (source metric
            # requests also use 44s/48s guards). Do not alter quota or ledger.
            need(PATHS.count(qualifier.OLAP)==3 and review.limits[1]*2>=70)
            review.current()
            doc={"format":"IDENTITY_CUSTODY_ONLY_QUALIFICATION_HOLD",
                 "review_sha256":review.pin,"original_arm_sha256":review.old_arm_pin,
                 "identity_sha256":review.identity_pin,"account":str(review.scope.account),
                 "revision":str(review.scope.revision),"mapping":review.scope.mapping,
                 "department":review.department,"identity_observed_at":review.observed.isoformat(),
                 "gate_finished_at":observed.isoformat(),"account_not_before":not_before.isoformat(),
                 "attempts":attempts,"method_not_before":{b:t.isoformat() for _,b,t in methods},
                 "limits":review.limits,"reason":"EXACT_977_PACING_INCOMPATIBLE"}
    finally:
        conn.close()
    raw=json.dumps(doc,sort_keys=True,separators=(",",":")).encode()
    review.current()
    fd=os.open(review.state_dir/"custody.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as file:
        file.write(raw);file.flush();os.fsync(file.fileno())
    return digest(raw)


def main():
    if len(sys.argv)==1:
        print("IDENTITY_HANDOFF_OFF_NO_DATABASE_NO_PROVIDER")
        return 0
    try:
        need(len(sys.argv)==4 and sys.argv[1]=="--capture-readonly")
        pin=capture(load(*sys.argv[2:]))
        # Pin is for the independent local reviewer only, never repository.
        print("IDENTITY_CUSTODY_CAPTURED_EXACT_977_HOLD",pin,flush=True)
        return 0
    except BaseException:
        print("IDENTITY_CUSTODY_HOLD_NO_PROVIDER",flush=True)
        return 78


if __name__=="__main__":
    raise SystemExit(main())
