"""Persistent synthetic release journal; conservative startup reconciliation."""
from dataclasses import asdict,dataclass
import fcntl
import json
import os
from pathlib import Path
import sqlite3

from delivery import Hold,need,canonical,parse,hex40,hex64,integer,fsync_dir

PENDING=("PREPARED","SWITCHING","ROLLBACK_PENDING","HOLD")

@dataclass(frozen=True)
class Version:
    source_sha:str
    config_id:str
    artifact_sha256:str

def version(value):
    need(type(value) is dict and set(value)=={"source_sha","config_id","artifact_sha256"} and
         hex40(value["source_sha"]) and hex64(value["config_id"]) and hex64(value["artifact_sha256"]),"RUNTIME_IDENTITY")
    return Version(**value)

class Journal:
    def __init__(self,state,target,initial=None):
        self.state=Path(state);self.target=target
        self.lock=os.open(self.state/"release.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
        try:
            fcntl.flock(self.lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            path=self.state/"journal.sqlite"
            need(not path.is_symlink(),"JOURNAL_SYMLINK")
            if initial is None:need(path.is_file(),"NOT_PROVISIONED")
            else:need(not path.exists(),"ALREADY_PROVISIONED")
            self.db=sqlite3.connect(path,isolation_level=None,timeout=2)
            self.db.row_factory=sqlite3.Row
            self.db.execute("PRAGMA journal_mode=DELETE")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA foreign_keys=ON")
            if initial is not None:
                self.db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE state(id INTEGER PRIMARY KEY CHECK(id=1), target TEXT NOT NULL,
                      active BLOB NOT NULL, active_approval TEXT, highest_seq INTEGER NOT NULL,
                      rev_generation INTEGER NOT NULL, rev_digest TEXT NOT NULL, clock_floor INTEGER NOT NULL, revoked BLOB NOT NULL);
                    CREATE TABLE attempts(approval_id TEXT PRIMARY KEY, sequence INTEGER UNIQUE NOT NULL,
                      phase TEXT NOT NULL CHECK(phase IN ('PREPARED','SWITCHING','ROLLBACK_PENDING','HOLD',
                        'COMMITTED','ABORTED','ROLLED_BACK')),
                      claim BLOB NOT NULL, previous BLOB NOT NULL, candidate BLOB NOT NULL);
                    COMMIT;
                """)
                with self.transaction():
                    self.db.execute("INSERT INTO state VALUES(1,?,?,NULL,0,0,'',0,?)",(target,canonical(asdict(initial)),canonical({"approval_ids":[],"artifact_hashes":[],"key_hashes":[]})))
                fsync_dir(self.state)
            need(self.meta()["target"]==target,"JOURNAL_TARGET")
        except BaseException:
            if hasattr(self,"db"):self.db.close()
            os.close(self.lock);raise
    def close(self):
        self.db.close();os.close(self.lock)
    from contextlib import contextmanager
    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:yield
        except BaseException:self.db.execute("ROLLBACK");raise
        else:self.db.execute("COMMIT")
    def meta(self):
        row=self.db.execute("SELECT * FROM state WHERE id=1").fetchone()
        need(row is not None,"JOURNAL_MISSING")
        return row
    def active(self):return version(parse(self.meta()["active"]))
    def pending(self):
        rows=self.db.execute("SELECT * FROM attempts WHERE phase IN ('PREPARED','SWITCHING','ROLLBACK_PENDING','HOLD')").fetchall()
        need(len(rows)<=1,"JOURNAL_MULTIPLE_PENDING")
        return rows[0] if rows else None
    def observe_revocations(self,generation,digest,now,revoked):
        need(integer(generation,1) and hex64(digest) and integer(now),"REVOCATION_STATE")
        with self.transaction():
            meta=self.meta()
            need(now>=meta["clock_floor"],"CLOCK_BACKWARD")
            need(generation>=meta["rev_generation"],"REVOCATION_REPLAY")
            need(generation!=meta["rev_generation"] or digest==meta["rev_digest"],"REVOCATION_EQUIVOCATION")
            old=parse(meta["revoked"])
            need(set(revoked)==set(old) and all(set(old[k])<=set(revoked[k]) for k in old),"REVOCATION_REMOVAL")
            self.db.execute("UPDATE state SET rev_generation=?,rev_digest=?,clock_floor=?,revoked=? WHERE id=1",
                            (generation,digest,now,canonical(revoked)))
    def prepare(self,claim,runtime):
        previous=Version(claim.base_sha,claim.base_config_id,claim.base_artifact_sha256)
        candidate=Version(claim.source_sha,claim.config_id,claim.artifact_sha256)
        need(runtime.observed()==(previous,True),"BASE_RUNTIME_MISMATCH")
        with self.transaction():
            meta=self.meta()
            need(self.pending() is None,"PENDING_RECONCILIATION")
            need(self.active()==previous,"STALE_BASE")
            need(claim.sequence>meta["highest_seq"] and not self.db.execute(
                "SELECT 1 FROM attempts WHERE approval_id=?",(claim.approval_id,)).fetchone(),"REPLAY")
            self.db.execute("INSERT INTO attempts VALUES(?,?,'PREPARED',?,?,?)",
                (claim.approval_id,claim.sequence,canonical(asdict(claim)),canonical(asdict(previous)),canonical(asdict(candidate))))
            # Approval consumed durably before any potential runtime mutation.
            self.db.execute("UPDATE state SET highest_seq=? WHERE id=1",(claim.sequence,))
    def exact_attempt(self,claim,phase):
        row=self.pending()
        need(row is not None and row["phase"]==phase and row["approval_id"]==claim.approval_id
             and row["claim"]==canonical(asdict(claim)),"APPROVAL_CHANGED")
        return row
    def begin_switch(self,claim,runtime):
        row=self.exact_attempt(claim,"PREPARED")
        previous=version(parse(row["previous"]));candidate=version(parse(row["candidate"]))
        need(self.active()==previous and runtime.observed()==(previous,True),"BASE_RUNTIME_MISMATCH")
        with self.transaction():
            self.db.execute("UPDATE attempts SET phase='SWITCHING' WHERE approval_id=?",(claim.approval_id,))
        # Only after committed durable SWITCHING may the adapter be invoked.
        return previous,candidate
    def commit(self,claim,runtime):
        row=self.exact_attempt(claim,"SWITCHING")
        candidate=version(parse(row["candidate"]))
        need(runtime.observed()==(candidate,True),"CANDIDATE_UNHEALTHY_OR_WRONG")
        with self.transaction():
            self.db.execute("UPDATE state SET active=?,active_approval=? WHERE id=1",
                            (canonical(asdict(candidate)),claim.approval_id))
            self.db.execute("UPDATE attempts SET phase='COMMITTED' WHERE approval_id=?",(claim.approval_id,))
    def mark(self,row,phase):
        with self.transaction():
            self.db.execute("UPDATE attempts SET phase=? WHERE approval_id=?",(phase,row["approval_id"]))
    def reconcile(self,runtime,*,fault=None):
        row=self.pending()
        actual,healthy=runtime.observed()
        if row is None:
            need(actual==self.active() and healthy,"ACTIVE_RUNTIME_MISMATCH")
            return "ACTIVE_OK"
        previous=version(parse(row["previous"]));candidate=version(parse(row["candidate"]))
        if row["phase"]=="HOLD":raise Hold("MANUAL_RECONCILIATION")
        if actual==previous and healthy:
            self.mark(row,"ROLLED_BACK" if row["phase"]=="ROLLBACK_PENDING" else "ABORTED")
            return "ROLLBACK_OK" if row["phase"]=="ROLLBACK_PENDING" else "ABORTED_OK"
        if row["phase"] in ("SWITCHING","ROLLBACK_PENDING") and actual==candidate:
            # Unknown or uncommitted candidate is NEVER promoted on restart,
            # even if healthy. Reconciliation may restore only exact known base.
            self.mark(row,"ROLLBACK_PENDING")
            if fault=="before-rollback":os._exit(79)
            runtime.replace(previous,healthy=True)
            if fault=="after-rollback":os._exit(79)
            need(runtime.observed()==(previous,True),"ROLLBACK_NOT_VERIFIED")
            self.mark(row,"ROLLED_BACK")
            return "ROLLBACK_OK"
        self.mark(row,"HOLD")
        raise Hold("UNKNOWN_RUNTIME")
    def check_current_revocation(self,revocation):
        meta=self.meta()
        need(meta["active_approval"] not in revocation["approval_ids"] and
             self.active().artifact_sha256 not in revocation["artifact_hashes"],"CURRENT_RELEASE_REVOKED")

class SyntheticRuntime:
    """Durable identity witness ONLY. No Docker/socket/deployment access."""
    def __init__(self,state):
        self.path=Path(state)/"synthetic-runtime.json"
    def observed(self):
        need(not self.path.is_symlink() and self.path.is_file(),"RUNTIME_WITNESS")
        value=parse(self.path.read_bytes())
        need(set(value)=={"version","healthy"} and type(value["healthy"]) is bool,"RUNTIME_WITNESS")
        return version(value["version"]),value["healthy"]
    def replace(self,candidate,*,healthy):
        temp=self.path.with_name("runtime-"+os.urandom(8).hex()+".next")
        with temp.open("xb") as f:
            f.write(canonical({"version":asdict(candidate),"healthy":healthy}));f.flush();os.fsync(f.fileno())
        os.replace(temp,self.path);fsync_dir(self.path.parent)
