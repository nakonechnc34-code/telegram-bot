"""Internal common account admission engine; concrete stores enforce authority."""
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from utils.iiko_roster_sync_budget import backoff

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
    ("roster", "/api/v2/access_token"): "auth",
    ("roster", "/api/employees/v1/attendance/list"): "attendance",
    ("stoplists", "/api/1/access_token"): "auth",
    ("stoplists", "/api/v2/access_token"): "auth",
    ("stoplists", "/api/1/organizations"): "dictionary",
    ("stoplists", "/api/1/terminal_groups"): "dictionary",
    ("stoplists", "/api/1/terminal_groups/is_alive"): "availability",
    ("stoplists", "/api/1/stop_lists"): "stoplists",
}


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


def _valid(authority, fixture_only):
    return (type(authority) is Authority and _uuid(authority.account)
            and _uuid(authority.revision) and authority.fixture_only is fixture_only
            and authority.owner_verified is True and authority.shared_verified is True)


class GateCore:
    def __init__(self, store, *, fixture_only, enabled):
        self.store = store
        self.fixture_only = fixture_only
        self.enabled = enabled
        prefix = "public.iiko_shared_fixture_" if fixture_only else "wokker_iiko_admission."
        self.account_table = prefix + "account"
        self.method_table = prefix + "method"
        self.attempt_table = prefix + "attempt"

    def _lock(self,cur,authority):
        cur.execute(f"""SELECT revision::text,active,owner::text,request::text,lease_until,
            observed_at,not_before,held
            FROM {self.account_table} WHERE account=%s FOR UPDATE""",
                    (str(authority.account),))
        row=cur.fetchone()
        if row is None or row[0]!=str(authority.revision):
            return None
        # Read DB clock after row lock: a queued SELECT may have evaluated
        # projected timestamps before blocking on the previous owner.
        cur.execute("SELECT clock_timestamp()")
        return (*row,cur.fetchone()[0])

    def claim(self,authority,lane,method,request,*,short_wait=False):
        """Commit a single permit before HTTP. Unknown/expired owner never auto-releases."""
        if not self.enabled():
            return "disabled", None
        if not _valid(authority,self.fixture_only) or type(lane) is not str or type(method) is not str or not _uuid(request):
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
            cur.execute(f"SELECT 1 FROM {self.attempt_table} WHERE account=%s AND request=%s",
                        (account,str(request)))
            if cur.fetchone():
                return "duplicate", None
            if owner is not None:
                if lease<=db_now:
                    cur.execute(f"UPDATE {self.account_table} SET held=TRUE WHERE account=%s",
                                (account,))
                    return "uncertain", None
                return "busy", None
            if held or not_before>db_now:
                if (short_wait is True and not held and db_now<not_before
                        and not_before-db_now<=timedelta(seconds=3)):
                    return "cooldown",None
                return "held", None
            # One account lock for both lanes before bucket checks. No independent
            # secondary route around this admission point.
            cur.execute(f"""SELECT not_before FROM {self.method_table}
                WHERE account=%s AND bucket=%s FOR UPDATE""",(account,bucket))
            m=cur.fetchone()
            if m is None:
                return "unqualified",None
            if m[0]>db_now:
                if short_wait is True and m[0]-db_now<=timedelta(seconds=3):
                    return "cooldown",None
                return "waiting",None
            cur.execute(f"SELECT count(*) FROM {self.attempt_table} WHERE account=%s",(account,))
            if cur.fetchone()[0]>=self.store.limits[3]:
                return "ledger_full",None
            owner=str(uuid4())
            cur.execute(f"""UPDATE {self.account_table}
                SET owner=%s,request=%s,lease_until=%s,observed_at=%s,
                    not_before=%s WHERE account=%s""",
                        (owner,str(request),db_now+timedelta(seconds=self.store.limits[2]),db_now,
                         db_now+timedelta(seconds=self.store.limits[0]),account))
            cur.execute(f"""UPDATE {self.method_table} SET not_before=%s
                WHERE account=%s AND bucket=%s""",(db_now+timedelta(seconds=self.store.limits[1]),account,bucket))
            cur.execute(f"""INSERT INTO {self.attempt_table}
                (account,request,owner,lane,method,state) VALUES(%s,%s,%s,%s,%s,'claimed')""",
                        (account,str(request),owner,lane,method))
            return "granted",Permit(authority.account,authority.revision,request,UUID(owner),lane,method)

    def finish(self,authority,permit,outcome,*,retry_after=None):
        """No provider call here. A completion may release only exact owned,
        unexpired, known-quiescent work; late 429 conservatively still records
        a global hold but never releases the expired owner.
        """
        if not self.enabled():
            return "disabled"
        if (not _valid(authority,self.fixture_only) or type(permit) is not Permit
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
            cur.execute(f"""SELECT owner::text,lane,method,state,limited_recorded
                    FROM {self.attempt_table} WHERE account=%s AND request=%s""",
                        (account,str(permit.request)))
            a=cur.fetchone()
            if a is None or a[:3]!=(str(permit.owner),permit.lane,permit.method):
                return "mismatch"
            # Exact late 429 may extend the account hold once. It never frees a
            # different or expired owner, and duplicate feedback does not extend it.
            if outcome=="limited" and not a[4]:
                indefinite,secs=backoff(retry_after)
                stamp=max(db_now,observed)
                cur.execute(f"""UPDATE {self.account_table}
                    SET observed_at=%s,not_before=CASE WHEN %s THEN 'infinity'::timestamptz
                      ELSE greatest(not_before,%s) END WHERE account=%s""",
                            (stamp,indefinite,stamp+timedelta(seconds=secs),account))
                cur.execute(f"""UPDATE {self.attempt_table} SET limited_recorded=TRUE
                    WHERE account=%s AND request=%s""",(account,str(permit.request)))
            if a[3]!="claimed":
                return "duplicate"
            if owner!=str(permit.owner) or request!=str(permit.request):
                return "mismatch"
            quiescent=(active is True and not held and db_now>=observed
                       and lease>db_now and outcome in ("complete","limited"))
            if not quiescent:
                cur.execute(f"UPDATE {self.account_table} SET held=TRUE WHERE account=%s",(account,))
                state="uncertain"
            else:
                cur.execute(f"""UPDATE {self.account_table} SET owner=NULL,
                    request=NULL,lease_until=NULL,observed_at=%s WHERE account=%s""",(db_now,account))
                state=outcome
            cur.execute(f"UPDATE {self.attempt_table} SET state=%s WHERE account=%s AND request=%s",
                        (state,account,str(permit.request)))
            return state
