"""Shared iiko ingestion kernel, OFF and synthetic-only until a reviewed transport bridge.

No HTTP code, credentials, legacy workers, portal imports or startup hooks.
The adapter receives only a server-provisioned scope and two business dates.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import re
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg2

CLOCK = ZoneInfo("Europe/Moscow")
SCHEMA = "wokker_iiko_kernel_lab."
MAX_ROWS = 500
MAX_BYTES = 256_000
# Logical payload cap; not a physical disk/WAL estimate. No automatic GC.
MAX_ACCOUNT_BYTES = 64 * 1024 * 1024
MAX_ACCOUNT_VERSIONS = 8192
_FRESH_SECONDS = 600


@dataclass(frozen=True)
class Scope:
    account: UUID
    revision: UUID
    restaurant: str
    mapping: str


@dataclass(frozen=True)
class Observation:
    scope: Scope
    observed_at: datetime
    complete: bool
    rows: dict


class KnownFailure(Exception):
    """Only for a proven completed transport; uncertainty must HOLD."""
    def __init__(self, limited=False):
        self.limited = limited is True


def _valid(scope):
    return (type(scope) is Scope
            and all(type(x) is UUID and x.int for x in (scope.account, scope.revision))
            and type(scope.restaurant) is str
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", scope.restaurant) is not None
            and type(scope.mapping) is str
            and re.fullmatch(r"[a-f0-9]{64}", scope.mapping) is not None)


def _money(value):
    if type(value) not in (str, int, Decimal):
        raise ValueError
    if type(value) is str and not re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,2})?", value):
        raise ValueError
    n = Decimal(value)
    if not n.is_finite() or abs(n) > Decimal("1000000000000") or n != n.quantize(Decimal(".01")):
        raise ValueError
    return format(n.quantize(Decimal(".01")), "f")


def _normalize(rows):
    if type(rows) is not list or not 1 <= len(rows) <= MAX_ROWS:
        # Empty is unverified, never a zero-sales snapshot. A future adapter
        # needs independent empty proof before supporting it.
        raise ValueError
    result, seen = [], set()
    for r in rows:
        if type(r) is not dict or set(r) != {"hour", "payment", "amount", "hour_checks", "hour_discount", "payment_checks"}:
            raise ValueError
        hour, label = r["hour"], r["payment"]
        if (type(hour) is not int or not 0 <= hour < 24 or type(label) is not str
                or not 1 <= len(label) <= 150 or label.strip() != label or not label.isprintable()
                or (hour, label) in seen):
            raise ValueError
        seen.add((hour, label))
        for k in ("hour_checks", "payment_checks"):
            if r[k] is not None and (type(r[k]) is not int or not 0 <= r[k] <= 2147483647):
                raise ValueError
        if (r["hour_checks"] is None) != (r["hour_discount"] is None):
            raise ValueError
        if r["hour_checks"] is None and r["payment_checks"] is not None:
            raise ValueError
        result.append(dict(r, amount=_money(r["amount"]),
                           hour_discount=None if r["hour_discount"] is None else _money(r["hour_discount"])))
    for h in {r["hour"] for r in result}:
        group = [r for r in result if r["hour"] == h]
        known = [r["hour_checks"] is not None for r in group]
        payment = [r["payment_checks"] is not None for r in group]
        if (any(known) != all(known) or any(payment) != all(payment)
                or all(payment) and sum(r["payment_checks"] for r in group) != sum(r["hour_checks"] for r in group)):
            raise ValueError
    payload = json.dumps(sorted(result, key=lambda x:(x["hour"],x["payment"])),
                         ensure_ascii=False, sort_keys=True, separators=(",",":")).encode()
    if len(payload) > MAX_BYTES:
        raise ValueError
    return payload.decode(), hashlib.sha256(payload).hexdigest()


class Kernel:
    """One durable owner per account. No automatic takeover after uncertain HTTP."""
    def __init__(self, connect, *, enabled=False, fixture_only=False):
        self.connect = connect
        self.enabled = enabled is True and fixture_only is True

    def _transaction(self, work):
        conn = self.connect()
        try:
            with conn, conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='5s'")
                cur.execute("SET LOCAL lock_timeout='3s'")
                cur.execute("SET LOCAL search_path=pg_catalog")
                cur.execute("""SELECT current_database(),session_user,current_user,
                    rolcanlogin,rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication
                    FROM pg_roles WHERE rolname=current_user""")
                if cur.fetchone() != ("wokker_iiko_kernel_fixture","wokker_iiko_kernel_writer",
                                      "wokker_iiko_kernel_writer",True,False,False,False,False,False):
                    raise ValueError("fixture_identity")
                return work(cur)
        finally:
            conn.close()

    def _claim(self, scope):
        def work(cur):
            cur.execute("SELECT active,owner,held,not_before,claimed_at FROM "+SCHEMA+"account WHERE account=%s AND revision=%s FOR UPDATE",
                        (str(scope.account),str(scope.revision)))
            account = cur.fetchone()
            if account is None or not account[0]:
                return "unqualified",None,None
            cur.execute("SELECT clock_timestamp()")
            now=cur.fetchone()[0]
            if account[2] or account[1]:
                if account[2] or account[4] is None or now<account[4] or now-account[4]>timedelta(seconds=90):
                    cur.execute("UPDATE "+SCHEMA+"account SET held=true WHERE account=%s",(str(scope.account),))
                    return "hold",None,None
                return "busy",None,None
            if account[3]>now:
                return "cooldown",None,None
            cur.execute("SELECT active,next_due FROM "+SCHEMA+"plan WHERE account=%s AND revision=%s AND restaurant=%s AND mapping=%s",
                        (str(scope.account),str(scope.revision),scope.restaurant,scope.mapping))
            plan=cur.fetchone()
            if plan is None or not plan[0]:
                return "unqualified",None,None
            if plan[1]>now:
                return "cached",None,None
            token=str(uuid4())
            cur.execute("UPDATE "+SCHEMA+"account SET owner=%s,claimed_at=%s WHERE account=%s",
                        (token,now,str(scope.account)))
            cur.execute("UPDATE "+SCHEMA+"plan SET state='running' WHERE account=%s AND revision=%s AND restaurant=%s",
                        (str(scope.account),str(scope.revision),scope.restaurant))
            return "claimed",token,now
        return self._transaction(work)

    def _finish(self,scope,token,claimed,normalized,observed,outcome):
        def work(cur):
            cur.execute("SELECT active,owner::text,held,claimed_at,logical_bytes,version_count FROM "+SCHEMA+"account WHERE account=%s AND revision=%s FOR UPDATE",
                        (str(scope.account),str(scope.revision)))
            account=cur.fetchone()
            if account is None or account[1]!=token:
                return "hold"
            cur.execute("SELECT clock_timestamp()")
            now=cur.fetchone()[0]
            cur.execute("SELECT active,mapping FROM "+SCHEMA+"plan WHERE account=%s AND revision=%s AND restaurant=%s FOR UPDATE",
                        (str(scope.account),str(scope.revision),scope.restaurant))
            plan=cur.fetchone()
            state=outcome
            if (not account[0] or account[2] or account[3]!=claimed or now<claimed
                    or now-claimed>timedelta(seconds=90) or plan!=(True,scope.mapping)):
                state="hold"
            if state=="published":
                if not claimed<=observed<=now:
                    state="hold"
                else:
                    cur.execute("SELECT max(observed_at) FROM "+SCHEMA+"publication WHERE account=%s AND revision=%s AND restaurant=%s AND business_day=ANY(%s::date[])",
                                (str(scope.account),str(scope.revision),scope.restaurant,list(normalized)))
                    previous=cur.fetchone()[0]
                    if previous is not None and previous>=observed:
                        state="hold"
            generations={}
            if state=="published":
                for day,(_,digest) in normalized.items():
                    cur.execute("SELECT l.generation,s.digest FROM "+SCHEMA+"publication l JOIN "+SCHEMA+"snapshot s USING(account,revision,restaurant,business_day,generation) WHERE l.account=%s AND l.revision=%s AND l.restaurant=%s AND l.business_day=%s",
                                (str(scope.account),str(scope.revision),scope.restaurant,day))
                    previous=cur.fetchone()
                    changed=previous is None or previous[1]!=digest
                    generations[day]=(1 if previous is None else previous[0]+int(changed),changed)
                added_bytes=sum(len(normalized[d][0].encode()) for d,(_,changed) in generations.items() if changed)
                added_versions=sum(int(changed) for _,changed in generations.values())
                if (max(v[0] for v in generations.values())>2048
                        or account[4]+added_bytes>MAX_ACCOUNT_BYTES or account[5]+added_versions>MAX_ACCOUNT_VERSIONS):
                    state="hold"
            if state=="published":
                for day,(payload,digest) in normalized.items():
                    gen,changed=generations[day]
                    if changed:
                        cur.execute("INSERT INTO "+SCHEMA+"snapshot (account,revision,restaurant,mapping,business_day,generation,observed_at,payload,digest,canonical_bytes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)",
                                    (str(scope.account),str(scope.revision),scope.restaurant,scope.mapping,day,gen,observed,payload,digest,len(payload.encode())))
                    cur.execute("INSERT INTO "+SCHEMA+"publication (account,revision,restaurant,business_day,generation,observed_at) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (account,revision,restaurant,business_day) DO UPDATE SET generation=EXCLUDED.generation,observed_at=EXCLUDED.observed_at",
                                (str(scope.account),str(scope.revision),scope.restaurant,day,gen,observed))
            if state=="published":
                cur.execute("UPDATE "+SCHEMA+"account SET logical_bytes=logical_bytes+%s,version_count=version_count+%s WHERE account=%s",
                            (added_bytes,added_versions,str(scope.account)))
            if state=="hold":
                cur.execute("UPDATE "+SCHEMA+"account SET held=true WHERE account=%s",(str(scope.account),))
            else:
                cooldown = 1800 if state=="limited" else 10
                cur.execute("UPDATE "+SCHEMA+"account SET owner=NULL,claimed_at=NULL,not_before=%s WHERE account=%s",
                            (now+timedelta(seconds=cooldown),str(scope.account)))
            if plan is not None:
                seconds=180 if state=="published" else 1800 if state=="limited" else 90
                cur.execute("UPDATE "+SCHEMA+"plan SET state=%s,next_due=%s WHERE account=%s AND revision=%s AND restaurant=%s",
                            (state,now+timedelta(seconds=seconds),str(scope.account),str(scope.revision),scope.restaurant))
            return state
        return self._transaction(work)

    def _complete(self,scope,token,claimed,normalized,observed,outcome):
        try:
            return self._finish(scope,token,claimed,normalized,observed,outcome)
        except psycopg2.Error:
            # A rolled back/unknown publication never permits provider replay.
            # Best-effort exact owner HOLD; if DB is unavailable, the durable
            # prior claim is still fenced and expires into HOLD, not a retry.
            def mark(cur):
                cur.execute("UPDATE "+SCHEMA+"account SET held=true WHERE account=%s AND revision=%s AND owner=%s RETURNING account",
                            (str(scope.account),str(scope.revision),token))
                if cur.fetchone():
                    cur.execute("UPDATE "+SCHEMA+"plan SET state='hold' WHERE account=%s AND revision=%s AND restaurant=%s AND mapping=%s",
                                (str(scope.account),str(scope.revision),scope.restaurant,scope.mapping))
            try:
                self._transaction(mark)
            except psycopg2.Error:
                pass
            return "hold"

    def run(self, scope, adapter):
        if not self.enabled:
            return "disabled"
        if not _valid(scope) or not callable(adapter):
            return "unqualified"
        try:
            state,token,claimed=self._claim(scope)
        except psycopg2.Error:
            return "hold"
        if state!="claimed":
            return state
        day=claimed.astimezone(CLOCK).date()
        days=(day-timedelta(days=1),day)
        try:
            observation=adapter(scope,days)
            if (type(observation) is not Observation or observation.complete is not True
                    or observation.scope!=scope or type(observation.rows) is not dict
                    or set(observation.rows)!=set(days)
                    or type(observation.observed_at) is not datetime
                    or observation.observed_at.utcoffset()!=timedelta(0)):
                raise ValueError
            normalized={d:_normalize(observation.rows[d]) for d in days}
        except KnownFailure as exc:
            return self._complete(scope,token,claimed,{},None,"limited" if exc.limited else "failed")
        except Exception:
            # Unknown or unqualified provider response: preserve existing data
            # and ownership; require explicit, separately verified quiescence.
            return self._complete(scope,token,claimed,{},None,"hold")
        return self._complete(scope,token,claimed,normalized,observation.observed_at,"published")
