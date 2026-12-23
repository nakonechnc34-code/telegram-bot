"""Private Sync Core persistence primitives. No startup hook, routes or network IO.

Caller explicitly supplies a short-lived transaction cursor. Caller must verify
scope again at publish/serve and commit atomically; private rows never contain
names, raw iiko payloads, employee UUIDs or credentials. Default OFF until a
separate integration/activation is approved.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re
import hashlib
import hmac
import json
from zoneinfo import ZoneInfo
from utils.iiko_data_quality import reconcile_counts

_MOSCOW = ZoneInfo('Europe/Moscow')
_SCOPE = re.compile(r'[0-9a-f]{64}')
FRESH = timedelta(minutes=5)
RETENTION = timedelta(minutes=15)


@dataclass(frozen=True, repr=False)
class Scope:
    point_key: str
    work_date: date
    revision: str
    allowed_ids: tuple[int, ...]

    def __post_init__(self):
        if (type(self.point_key) is not str or not 1 <= len(self.point_key) <= 200
                or any(ord(c)<32 or ord(c)==127 for c in self.point_key)
                or type(self.work_date) is not date or type(self.revision) is not str
                or _SCOPE.fullmatch(self.revision) is None or type(self.allowed_ids) is not tuple
                or not 1 <= len(self.allowed_ids) <= 100
                or any(type(uid) is not int or uid<1 or uid>2**63-1 for uid in self.allowed_ids)
                or tuple(sorted(set(self.allowed_ids))) != self.allowed_ids):
            raise ValueError('Invalid snapshot scope')

    def db_key(self):
        return self.point_key, self.work_date, self.revision


def scope_from_point(point, authorized_ids):
    """Bind cached generation to exact verified point, credentials and current ID set.

    Callers must obtain point from current load_network_point and recheck it;
    this is not an authorization decision. Only the opaque keyed digest is stored.
    """
    from utils.iiko_roster_network import NetworkPoint
    if type(point) is not NetworkPoint or type(authorized_ids) is not tuple:
        raise ValueError('Invalid verified point')
    if (not authorized_ids or any(type(uid) is not int or uid<1 for uid in authorized_ids)
            or tuple(sorted(set(authorized_ids))) != authorized_ids):
        raise ValueError('Invalid authorized IDs')
    subset=tuple((uid,remote) for uid,remote in point.employees if uid in authorized_ids)
    if tuple(uid for uid,_ in subset)!=authorized_ids:
        raise ValueError('Unknown authorized ID')
    payload=json.dumps((2,point.valid_through.isoformat() if point.valid_through else None,
                        point.restaurant_key,point.date.isoformat(),point.organization_id,
                        point.attendance_types,tuple(point.employees),subset,point.app_id,point.client_secret),
                       ensure_ascii=True,separators=(',',':')).encode('utf-8')
    digest=hmac.new(point.api_key.encode('utf-8'),payload,hashlib.sha256).hexdigest()
    return Scope(point.restaurant_key,point.date,digest,authorized_ids)


def with_link_revision(scope, verification_revision, api_key):
    """Separate an opt-in verified overlay from base snapshots and superseded approvals."""
    if type(scope) is not Scope or type(verification_revision) is not str or not _SCOPE.fullmatch(verification_revision):
        raise ValueError("Invalid reviewed-link generation")
    material=("effective-same-home-v1:"+scope.revision+":"+verification_revision).encode("ascii")
    rev=hmac.new(api_key.encode("utf-8"),material,hashlib.sha256).hexdigest()
    return Scope(scope.point_key,scope.work_date,rev,scope.allowed_ids)


@dataclass(frozen=True, repr=False)
class Fact:
    user_id: int
    started_at: datetime
    ended_at: datetime | None = None


@dataclass(frozen=True, repr=False)
class Result:
    state: str
    observed_at: datetime | None = None
    facts: tuple[Fact,...] = ()
    # (validated rows, distinct staff), only for the exact generation.
    source_counts: tuple[int,int] | None = None


UNAVAILABLE = Result('unavailable')


def _aware(value):
    return isinstance(value,datetime) and value.utcoffset() is not None


def _facts_valid(scope, observed, facts):
    if type(facts) is not tuple or len(facts)>len(scope.allowed_ids): return False
    seen=set()
    for fact in facts:
        if (type(fact) is not Fact or type(fact.user_id) is not int or fact.user_id not in scope.allowed_ids
                or fact.user_id in seen or not _aware(fact.started_at) or fact.started_at>observed
                or fact.started_at.astimezone(_MOSCOW).date()!=scope.work_date
                or (fact.ended_at is not None and (not _aware(fact.ended_at)
                    or not fact.started_at<fact.ended_at<=observed
                    or fact.ended_at.astimezone(_MOSCOW).date()!=scope.work_date))): return False
        seen.add(fact.user_id)
    return True


def _source_counts(sample, covered, projected):
    if (type(sample) is tuple and len(sample)==2 and all(type(n) is int for n in sample)
            and 0 <= projected <= sample[1] <= covered <= 100
            and sample[1] <= sample[0] <= 400 and bool(sample[1]) == bool(sample[0])):
        return sample
    return None


def issue_ticket(cur):
    """Issue before any provider I/O; no transaction held during HTTP."""
    cur.execute("SELECT nextval('wokker_sync_ticket'), clock_timestamp()")
    return tuple(cur.fetchone())


def publish(cur, scope, ticket, issued_at, observed_at, pilot_end, facts, *, verified_empty=False, complete=False, source_counts=None):
    """Only a complete validated provider read can replace an older snapshot."""
    if (type(scope) is not Scope or complete is not True or type(verified_empty) is not bool
            or type(ticket) is not int or not 1<=ticket<=2**63-1
            or not all(_aware(v) for v in (issued_at,observed_at,pilot_end))
            or not issued_at - timedelta(seconds=5) <= observed_at <= issued_at + timedelta(seconds=45)
            or observed_at >= pilot_end
            or not 0 <= (observed_at.astimezone(_MOSCOW).date()-scope.work_date).days <= 7
            or (verified_empty is not (not facts))
            or not _facts_valid(scope,observed_at,facts)):
        return False
    # A validated positive provider count cannot certify a zero projection.
    # Reject before the header update so the last good generation remains intact.
    sample=_source_counts(source_counts,len(scope.allowed_ids),len(facts))
    if verified_empty and source_counts is not None and (sample is None or
            reconcile_counts(sample[1],0).state != "reconciled"):
        return False
    expires=min(observed_at+RETENTION,pilot_end)
    # Header row lock, guarded by generation. If a newer writer won, never delete its facts.
    cur.execute('''INSERT INTO wokker_schedule_snapshot(point_key,work_date,scope_rev,ticket,observed_at,
                       expires_at,verified_empty,covered_count)
                   SELECT %s,%s,%s,%s,%s,%s,%s,%s
                   WHERE %s<=clock_timestamp()+interval '5 seconds'
                     AND %s>clock_timestamp() AND %s>clock_timestamp()
                   ON CONFLICT(point_key,work_date,scope_rev) DO UPDATE SET
                       ticket=excluded.ticket, observed_at=excluded.observed_at,
                       expires_at=excluded.expires_at, verified_empty=excluded.verified_empty,
                       covered_count=excluded.covered_count
                   WHERE wokker_schedule_snapshot.ticket<excluded.ticket
                     AND wokker_schedule_snapshot.observed_at<=excluded.observed_at
                   RETURNING ticket,(to_jsonb(wokker_schedule_snapshot) ? 'source_counts')''',(*scope.db_key(),ticket,observed_at,expires,verified_empty,len(scope.allowed_ids),
                                         observed_at,expires,pilot_end))
    won=cur.fetchone()
    if won is None: return False
    if sample is not None and won[1] is True:
        # Compatible with an unprovisioned column and pre-diagnostics writers:
        # the ticket is checked on read; facts + metrics commit together.
        cur.execute('''UPDATE wokker_schedule_snapshot SET source_counts=%s::bigint[]
                       WHERE (point_key,work_date,scope_rev,ticket)=(%s,%s,%s,%s)''',
                    ([ticket,*sample],*scope.db_key(),ticket))
    cur.execute('DELETE FROM wokker_schedule_fact WHERE (point_key,work_date,scope_rev)=(%s,%s,%s)',scope.db_key())
    if facts:
        cur.executemany('INSERT INTO wokker_schedule_fact(point_key,work_date,scope_rev,user_id,started_at,ended_at) VALUES(%s,%s,%s,%s,%s,%s)',
                        [(*scope.db_key(),fact.user_id,fact.started_at,fact.ended_at) for fact in facts])
    return True


def read(cur, scope, now):
    """Use one MVCC statement to read one generation. Authorization is caller-bound."""
    if (type(scope) is not Scope or not _aware(now)
            or not 0 <= (now.astimezone(_MOSCOW).date()-scope.work_date).days <= 7):return UNAVAILABLE
    cur.execute('''SELECT h.observed_at,h.expires_at,h.verified_empty,h.covered_count,
                          f.user_id,f.started_at,f.ended_at,h.ticket,to_jsonb(h)->'source_counts'
                   FROM wokker_schedule_snapshot h LEFT JOIN wokker_schedule_fact f
                     USING(point_key,work_date,scope_rev)
                   WHERE (h.point_key,h.work_date,h.scope_rev)=(%s,%s,%s)
                     AND h.expires_at>clock_timestamp() ORDER BY f.user_id''',scope.db_key())
    rows=cur.fetchall()
    return _decode_rows(scope, now, rows)


def _decode_rows(scope, now, rows):
    if not rows:return UNAVAILABLE
    observed,expires,empty,covered=rows[0][:4]
    if (not _aware(observed) or not _aware(expires) or not timedelta(0)<=now-observed<RETENTION
            or expires<=now or observed.astimezone(_MOSCOW).date()!=now.astimezone(_MOSCOW).date()
            or not 0<covered<=100 or covered!=len(scope.allowed_ids) or type(empty) is not bool):
        return UNAVAILABLE
    facts=tuple(Fact(row[4],row[5],row[6]) for row in rows if row[4] is not None)
    if (empty is not (not facts)) or not _facts_valid(scope,observed,facts):return UNAVAILABLE
    ticket,raw=rows[0][7:9]
    sample=None
    if type(raw) is list and len(raw)==3 and type(raw[0]) is int and raw[0]==ticket:
        sample=_source_counts(tuple(raw[1:]), covered, len(facts))
        # Old writers may have persisted a contradictory exact-generation zero.
        # Never substitute it for absence or overwrite it during a read.
        if empty and (sample is None or reconcile_counts(sample[1],0).state != "reconciled"):
            return UNAVAILABLE
    if now-observed>=FRESH:
        return Result('stale',observed,facts) if facts else UNAVAILABLE
    return Result('empty' if empty else 'ready',observed,facts,sample)


def read_many(cur, scopes, now):
    """Bounded single MVCC read for verified exact generations; no cross-point scan."""
    if not _aware(now) or len(scopes)>100 or any(type(s) is not Scope or not 0 <=
            (now.astimezone(_MOSCOW).date()-s.work_date).days <= 7 for s in scopes):
        raise ValueError("Invalid snapshot batch")
    by_key={s.db_key():s for s in scopes}
    if len(by_key)!=len(scopes):
        raise ValueError("Duplicate snapshot scope")
    if not scopes:
        return {}
    cur.execute("""SELECT h.point_key,h.work_date,h.scope_rev,
                          h.observed_at,h.expires_at,h.verified_empty,h.covered_count,
                          f.user_id,f.started_at,f.ended_at,h.ticket,to_jsonb(h)->'source_counts'
                   FROM unnest(%s::text[], %s::date[], %s::text[]) k(point_key,work_date,scope_rev)
                   JOIN wokker_schedule_snapshot h USING(point_key,work_date,scope_rev)
                   LEFT JOIN wokker_schedule_fact f USING(point_key,work_date,scope_rev)
                   WHERE h.expires_at>clock_timestamp()
                   ORDER BY h.point_key,h.work_date,h.scope_rev,f.user_id LIMIT 10101""",
                ([s.point_key for s in scopes],[s.work_date for s in scopes],[s.revision for s in scopes]))
    rows=cur.fetchall()
    if len(rows)>10000:
        raise ValueError("Snapshot overflow")
    grouped={}
    for row in rows:
        key=tuple(row[:3])
        if key not in by_key:
            raise ValueError("Unexpected snapshot scope")
        grouped.setdefault(key,[]).append(row[3:])
    return {key:_decode_rows(scope,now,grouped.get(key,())) for key,scope in by_key.items()}


def prune(cur, limit=100):
    if type(limit) is not int or not 1<=limit<=100: raise ValueError('Invalid GC batch')
    cur.execute('''WITH expired AS (SELECT point_key,work_date,scope_rev FROM wokker_schedule_snapshot
                   WHERE expires_at<=clock_timestamp() ORDER BY expires_at LIMIT %s FOR UPDATE SKIP LOCKED)
                   DELETE FROM wokker_schedule_snapshot h USING expired e
                   WHERE (h.point_key,h.work_date,h.scope_rev)=(e.point_key,e.work_date,e.scope_rev)''',(limit,))
    return cur.rowcount
