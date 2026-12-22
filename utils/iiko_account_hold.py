"""Optional shared-account 429 feedback. No quota on normal Sales calls."""
from math import ceil,isinf
from threading import Lock
from uuid import UUID
import os,time
from utils.iiko_roster_sync_budget import backoff
_lock=Lock()
_local={}

class CoordinationUnavailable(ValueError): pass
class AccountPaused(ValueError):
    def __init__(self,seconds):
        super().__init__('iiko account paused')
        self.seconds=seconds

def configured():
    if os.getenv('WOKKER_IIKO_ACCOUNT_HOLD_ENABLED')!='1':return None
    try:return UUID(os.getenv('WOKKER_IIKO_ACCOUNT_HOLD_SCOPE',''))
    except (ValueError,TypeError):raise CoordinationUnavailable('account configuration unavailable') from None

def pending(cur,scope):
    cur.execute("SELECT CASE WHEN not_before='infinity' THEN 86401 WHEN not_before<=clock_timestamp() THEN 0 ELSE greatest(1,ceil(extract(epoch from(not_before-clock_timestamp())))) END FROM wokker_iiko_account_hold WHERE scope=%s",(str(scope),))
    row=cur.fetchone()
    if row is None:raise CoordinationUnavailable('account not provisioned')
    return int(row[0])

def record(cur,scope,retry):
    hold,n=backoff(retry)
    cur.execute("UPDATE wokker_iiko_account_hold SET not_before=greatest(not_before,CASE WHEN %s THEN 'infinity'::timestamptz ELSE clock_timestamp()+make_interval(secs=>%s) END) WHERE scope=%s RETURNING 1",(hold,n,str(scope)))
    if cur.fetchone() is None:raise CoordinationUnavailable('account not provisioned')

def transaction(fn,*args):
    try:
        from db import get_conn
        with get_conn() as db,db.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='300ms'")
            cur.execute("SET LOCAL lock_timeout='100ms'")
            return fn(cur,*args)
    except CoordinationUnavailable:raise
    except Exception:raise CoordinationUnavailable('account coordination unavailable') from None

def note_local(scope,retry):
    indefinite,secs=backoff(retry);now=time.monotonic()
    with _lock:
        for k,v in tuple(_local.items()):
            if v<=now:del _local[k]
        _local[scope]=max(_local.get(scope,now),float('inf') if indefinite else now+secs)

def check(scope):
    with _lock:rem=_local.get(scope,0)-time.monotonic()
    if rem>0:raise AccountPaused(86401 if isinf(rem) else max(1,ceil(rem)))
    n=transaction(pending,scope)
    if n:raise AccountPaused(n)

def report(scope,retry):
    note_local(scope,retry)
    try:transaction(record,scope,retry)
    except CoordinationUnavailable:pass  # retain actual 429 and the process-local hold
