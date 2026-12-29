"""Shared account admission rehearsal using only the isolated fixture database.

No HTTP, credential retrieval, real Sales wiring or runtime registration.
The existing FixtureStore protects host/db/role; this module additionally
requires an explicit dedicated fixture flag on every operation.
"""
from dataclasses import dataclass
from datetime import timedelta
import os
from uuid import UUID, uuid4

from utils.iiko_roster_sync_budget import backoff
from utils.stoplists_outbox_fixture import FixtureStore, OutboxError

FLAG = "WOKKER_IIKO_SHARED_ADMISSION_FIXTURE"
# These are exact existing Sales read paths, plus four stop-list reads. Fixed
# grouping is a conservative synthetic model, not an actual provider quota.
METHODS = {
    ("sales", "/api/v2/access_token"): "auth",
    ("sales", "/api/1/organizations"): "dictionary",
    ("sales", "/api/reporting/v1/olap/columns/get"): "metadata",
    ("sales", "/api/reporting/v1/olap/get"): "olap",
    ("sales", "/api/inventory/v2/organizations/tree"): "dictionary",
    ("sales", "/api/reporting/v1/olap/presets/list"): "metadata",
    ("sales", "/api/nomenclature/v2/product/list"): "dictionary",
    ("stoplists", "/api/1/organizations"): "dictionary",
    ("stoplists", "/api/1/terminal_groups"): "dictionary",
    ("stoplists", "/api/1/terminal_groups/is_alive"): "availability",
    ("stoplists", "/api/1/stop_lists"): "stoplists",
}
MAX_ATTEMPTS = 10000  # fixture ledger; no eviction of uncertain/old identity


@dataclass(frozen=True)
class Authority:
    account: UUID
    revision: UUID
    fixture_only: bool
    # Must represent a separately qualified actual token owner *and* all
    # consumers sharing normal admission in future production adaptation.
    owner_verified: bool
    shared_verified: bool


@dataclass(frozen=True)
class Permit:
    account: UUID
    revision: UUID
    request: UUID
    owner: UUID
    lane: str
    method: str


def _uuid(value):
    return type(value) is UUID and bool(value.int)


def _valid(authority):
    return (type(authority) is Authority and _uuid(authority.account)
            and _uuid(authority.revision) and authority.fixture_only is True
            and authority.owner_verified is True and authority.shared_verified is True)


class Gate:
    def __init__(self, store):
        if type(store) is not FixtureStore:
            raise OutboxError("fixture_only")
        self.store = store

    def _lock(self,cur,authority):
        cur.execute("""SELECT revision::text,active,owner::text,request::text,lease_until,
            observed_at,not_before,held
            FROM public.iiko_shared_fixture_account WHERE account=%s FOR UPDATE""",
                    (str(authority.account),))
        row=cur.fetchone()
        if row is None or row[0]!=str(authority.revision):
            return None
        # Read DB clock after row lock: a queued SELECT may have evaluated
        # projected timestamps before blocking on the previous owner.
        cur.execute("SELECT clock_timestamp()")
        return (*row,cur.fetchone()[0])

    def claim(self,authority,lane,method,request):
        """Commit a single permit before HTTP. Unknown/expired owner never auto-releases."""
        if os.getenv(FLAG)!="1":
            return "disabled", None
        if not _valid(authority) or type(lane) is not str or type(method) is not str or not _uuid(request):
            return "unqualified", None
        bucket=METHODS.get((lane,method))
        if bucket is None:
            return "unsupported", None
        account=str(authority.account)
        with self.store.transaction() as cur:
            row=self._lock(cur,authority)
            if row is None or row[1] is not True:
                return "unqualified", None
            _,_,owner,_,lease,observed,not_before,held,db_now=row
            if db_now<observed:
                return "clock_regression", None
            cur.execute("SELECT 1 FROM public.iiko_shared_fixture_attempt WHERE account=%s AND request=%s",
                        (account,str(request)))
            if cur.fetchone():
                return "duplicate", None
            if owner is not None:
                if lease<=db_now:
                    cur.execute("UPDATE public.iiko_shared_fixture_account SET held=TRUE WHERE account=%s",
                                (account,))
                    return "uncertain", None
                return "busy", None
            if held or not_before>db_now:
                return "held", None
            # One account lock for both lanes before bucket checks. No independent
            # secondary route around this admission point.
            cur.execute("""SELECT not_before FROM public.iiko_shared_fixture_method
                WHERE account=%s AND bucket=%s FOR UPDATE""",(account,bucket))
            m=cur.fetchone()
            if m is None:
                return "unqualified",None
            if m[0]>db_now:
                return "waiting",None
            cur.execute("SELECT count(*) FROM public.iiko_shared_fixture_attempt WHERE account=%s",(account,))
            if cur.fetchone()[0]>=MAX_ATTEMPTS:
                return "ledger_full",None
            owner=str(uuid4())
            cur.execute("""UPDATE public.iiko_shared_fixture_account
                SET owner=%s,request=%s,lease_until=%s,observed_at=%s,
                    not_before=%s WHERE account=%s""",
                        (owner,str(request),db_now+timedelta(seconds=30),db_now,
                         db_now+timedelta(seconds=5),account))
            cur.execute("""UPDATE public.iiko_shared_fixture_method SET not_before=%s
                WHERE account=%s AND bucket=%s""",(db_now+timedelta(seconds=30),account,bucket))
            cur.execute("""INSERT INTO public.iiko_shared_fixture_attempt
                (account,request,owner,lane,method,state) VALUES(%s,%s,%s,%s,%s,'claimed')""",
                        (account,str(request),owner,lane,method))
            return "granted",Permit(authority.account,authority.revision,request,UUID(owner),lane,method)

    def finish(self,authority,permit,outcome,*,retry_after=None):
        """No provider call here. A completion may release only exact owned,
        unexpired, known-quiescent work; late 429 conservatively still records
        a global hold but never releases the expired owner.
        """
        if os.getenv(FLAG)!="1":
            return "disabled"
        if (not _valid(authority) or type(permit) is not Permit
            or (permit.account,permit.revision)!=(authority.account,authority.revision)
            or not _uuid(permit.owner) or not _uuid(permit.request)
            or type(permit.lane) is not str or type(permit.method) is not str
            or (permit.lane,permit.method) not in METHODS
            or type(outcome) is not str or outcome not in ("complete","limited","unknown","denied")):
            return "unqualified"
        account=str(authority.account)
        with self.store.transaction() as cur:
            row=self._lock(cur,authority)
            if row is None:
                return "unqualified"
            _,active,owner,request,lease,observed,not_before,held,db_now=row
            cur.execute("""SELECT owner::text,lane,method,state,limited_recorded
                    FROM public.iiko_shared_fixture_attempt WHERE account=%s AND request=%s""",
                        (account,str(permit.request)))
            a=cur.fetchone()
            if a is None or a[:3]!=(str(permit.owner),permit.lane,permit.method):
                return "mismatch"
            # Exact late 429 may extend the account hold once. It never frees a
            # different or expired owner, and duplicate feedback does not extend it.
            if outcome=="limited" and not a[4]:
                indefinite,secs=backoff(retry_after)
                stamp=max(db_now,observed)
                cur.execute("""UPDATE public.iiko_shared_fixture_account
                    SET observed_at=%s,not_before=CASE WHEN %s THEN 'infinity'::timestamptz
                      ELSE greatest(not_before,%s) END WHERE account=%s""",
                            (stamp,indefinite,stamp+timedelta(seconds=secs),account))
                cur.execute("""UPDATE public.iiko_shared_fixture_attempt SET limited_recorded=TRUE
                    WHERE account=%s AND request=%s""",(account,str(permit.request)))
            if a[3]!="claimed":
                return "duplicate"
            if owner!=str(permit.owner) or request!=str(permit.request):
                return "mismatch"
            quiescent=(active is True and not held and db_now>=observed
                       and lease>db_now and outcome in ("complete","limited"))
            if not quiescent:
                cur.execute("""UPDATE public.iiko_shared_fixture_account SET held=TRUE,
                    active=CASE WHEN %s THEN FALSE ELSE active END WHERE account=%s""",
                            (outcome=="denied",account))
                state="uncertain"
            else:
                cur.execute("""UPDATE public.iiko_shared_fixture_account SET owner=NULL,
                    request=NULL,lease_until=NULL,observed_at=%s WHERE account=%s""",(db_now,account))
                state=outcome
            cur.execute("UPDATE public.iiko_shared_fixture_attempt SET state=%s WHERE account=%s AND request=%s",
                        (state,account,str(permit.request)))
            return state
