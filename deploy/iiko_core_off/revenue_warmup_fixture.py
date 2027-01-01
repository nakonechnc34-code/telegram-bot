"""Four-call revenue qualification rehearsal, never a production entrypoint.

Historical gate attempts are immutable. Current 600s bucket gap forbids
the six-call #977 metric batch. Capture revenue only, never publish it.
"""
if __name__ == "__main__":
    print("CORE_REVENUE_WARMUP_OFF_NO_PROVIDER_NO_DATABASE")
    raise SystemExit(0)

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import socket
from uuid import UUID

from contract import need, digest, hexvalue, credentials_match, PATHS, UnixStore
import qualifier
from utils import iiko_sales, iiko_shared_admission as admission
from utils.modular_iiko_kernel import _normalize
from scripts import check_iiko_sales_access as access

FIX_ACCOUNT = UUID("cccceeee-1111-4444-8888-111111111111")
FIX_REVISION = UUID("ddddeeee-1111-4444-8888-222222222222")
ORG = "/api/1/organizations"
FOUR = PATHS[:4]
LIMITS = (2, 600, 60, 1000)
FORMAT = "CORE_REVENUE_WARMUP_FIXTURE_PRIVATE_V1_NOT_PUBLISHABLE"


@dataclass(frozen=True)
class ReconciledFixture:
    """Synthetic equivalent of a future independently pinned APPLIED receipt.

    The real reconciliation rollback-review proof is NOT an applied grant.
    No runtime constructor or real receipt parser is exposed here.
    """
    base: object
    prior_rows: tuple
    applied_snapshot: str
    receipt_sha: str

    def __getattr__(self, name):
        return getattr(self.base, name)

    def current(self):
        self.base.current()
        need(self.scope.account == FIX_ACCOUNT and self.scope.revision == FIX_REVISION
             and self.limits == LIMITS)
        hexvalue(self.applied_snapshot)
        hexvalue(self.receipt_sha)
        need(len(self.prior_rows) == 6 and len({row[0] for row in self.prior_rows}) == 6)
        for h, lane, method, state, limited in self.prior_rows:
            hexvalue(h)
            need(lane == "sales" and state in ("complete", "uncertain") and limited is False)
        need(Counter(r[2] for r in self.prior_rows) == {FOUR[0]: 5, ORG: 1})
        need(all(r[3] == "complete" for r in self.prior_rows if r[2] == ORG))


# Exact prior row and snapshot hash encoding from identity_continuation_fixture.py.
def stable_format(cur):
    # Deterministic canonical JSONB hashes are calculated entirely by PG.
    # Actual UUIDs, HMACs, owner/material never leave the SQL hash expression.
    cur.execute("SET LOCAL TIME ZONE 'UTC'")
    cur.execute("SET LOCAL DateStyle='ISO, YMD'")


def ledger_snapshot(cur):
    stable_format(cur)
    cur.execute("""SELECT encode(sha256(convert_to(jsonb_build_object(
        'account',(SELECT jsonb_agg(to_jsonb(a) ORDER BY account) FROM wokker_iiko_admission.account a),
        'methods',(SELECT jsonb_agg(to_jsonb(m) ORDER BY account,bucket) FROM wokker_iiko_admission.method m),
        'attempts',(SELECT jsonb_agg(to_jsonb(t) ORDER BY account,request) FROM wokker_iiko_admission.attempt t)
        )::text,'UTF8')),'hex')""")
    value,=cur.fetchone()
    return hexvalue(value)


def attempt_rows(cur,lock=False):
    stable_format(cur)
    # Lock prior and all existing attempts on a mutable transaction. Original
    # GateCore also locks account and the whole session advisory fence. The
    # hash identifies the exact previous row without exposing its UUIDs.
    cur.execute("""SELECT encode(sha256(convert_to(to_jsonb(a)::text,'UTF8')),'hex'),
        lane,method,state,limited_recorded
        FROM wokker_iiko_admission.attempt a ORDER BY request"""+(" FOR SHARE" if lock else ""))
    return cur.fetchall()


class Store(UnixStore):
    def checked_rows(self, cur, lock=False):
        rows = attempt_rows(cur, lock)
        need(6 <= len(rows) <= 10)
        before = set(self.arm.prior_rows)
        found = set(rows) & before
        need(found == before)
        new = [r for r in rows if r not in before]
        need(all(r[1] == "sales" and r[2] in FOUR and r[3] in
                 ("claimed", "complete", "limited", "uncertain") and type(r[4]) is bool for r in new))
        by_path = {r[2]: r for r in new}
        need(len(by_path) == len(new) and set(by_path) == set(FOUR[:len(new)]))
        need(all(by_path[p][3:] == ("complete", False) for p in FOUR[:max(0,len(new)-1)]))
        return by_path

    def verify(self, cur, lock):
        super().verify(cur, lock)
        self.checked_rows(cur, lock)

    def preflight(self):
        self.locked()
        conn = self._connect()
        try:
            conn.set_session(readonly=True, isolation_level="REPEATABLE READ")
            with conn, conn.cursor() as cur:
                self.verify(cur, False)
                need(self.checked_rows(cur) == {} and ledger_snapshot(cur) == self.arm.applied_snapshot)
                cur.execute("""SELECT active AND owner IS NULL AND request IS NULL
                    AND lease_until IS NULL AND NOT held AND not_before<=clock_timestamp()
                    FROM wokker_iiko_admission.account""")
                need(cur.fetchall() == [(True,)])
                cur.execute("""SELECT bucket,not_before<=clock_timestamp()
                    FROM wokker_iiko_admission.method ORDER BY bucket""")
                need(cur.fetchall() == [(b,True) for b in ("auth","dictionary","metadata","olap")])
        finally:
            conn.close()

    def final(self):
        self.locked()
        conn = self._connect()
        try:
            conn.set_session(readonly=True, isolation_level="REPEATABLE READ")
            with conn, conn.cursor() as cur:
                self.verify(cur, False)
                rows = self.checked_rows(cur)
                need(set(rows) == set(FOUR) and all(r[3:] == ("complete",False) for r in rows.values()))
                cur.execute("""SELECT active AND owner IS NULL AND request IS NULL
                    AND lease_until IS NULL AND NOT held FROM wokker_iiko_admission.account""")
                need(cur.fetchall() == [(True,)])
                return ledger_snapshot(cur)
        finally:
            conn.close()


class RevenueBoundary(qualifier.Boundary):
    def validate(self, path, payload, token):
        need(self.calls < len(FOUR) and path == FOUR[self.calls])
        super().validate(path,payload,token)

    def open(self, request, *, timeout):
        need(self.calls < len(FOUR))
        return super().open(request,timeout=timeout)


def stage(arm, result, final):
    # #914 canonical normalization; missing receipt metrics remain null.
    # This explicitly cannot become a complete #914 Observation.
    arm.current()
    need(type(result) is dict and set(result) == set(arm.days))
    days = {}
    for day in arm.days:
        need(type(result[day]) is list and bool(result[day]))
        rows = []
        for row in result[day]:
            need(type(row) is dict and set(row) ==
                 {"sale_date","total_amount","opening_hour","payment_method"} and row["sale_date"] == day)
            rows.append(dict(hour=row["opening_hour"],payment=row["payment_method"],
                             amount=row["total_amount"],hour_checks=None,hour_discount=None,
                             payment_checks=None))
        canonical, content_sha = _normalize(rows)
        days[str(day)] = {"rows":json.loads(canonical),"content_sha256":content_sha}
    document = {"format":FORMAT,"account":str(arm.scope.account),"revision":str(arm.scope.revision),
                "mapping":arm.scope.mapping,"restaurant":arm.scope.restaurant,"department":arm.department,
                "arm_sha256":arm.pin,"fixture_apply_receipt_sha256":arm.receipt_sha,
                "before_ledger_sha256":arm.applied_snapshot,"after_ledger_sha256":hexvalue(final),
                "observed_at":datetime.now(timezone.utc).isoformat(),
                "metrics_qualified":False,"publication_allowed":False,"days":days}
    raw = json.dumps(document,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    need(0 < len(raw) < 600_000)
    version = digest(raw)
    dirfd = os.open(arm.state_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        # Atomic link; no last-good pointer, no overwrite and no external writer.
        fd = os.open(".revenue.tmp",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=dirfd)
        with os.fdopen(fd,"wb") as file:
            file.write(raw);file.flush();os.fsync(file.fileno())
        os.link(".revenue.tmp",version+".json",src_dir_fd=dirfd,dst_dir_fd=dirfd,follow_symlinks=False)
        os.unlink(".revenue.tmp",dir_fd=dirfd)
        os.fsync(dirfd)
    finally:
        os.close(dirfd)
    return version


def run_fixture(arm, values):
    # Closed, loopback-only CI. A real network bridge and actual APPLIED
    # authority receipt integration are deliberately not installed.
    need(type(arm) is ReconciledFixture and {n for _,n in socket.if_nameindex()} == {"lo"})
    qualifier.check_env();qualifier.secure_local(arm);credentials_match(arm,values);arm.current()
    store = Store(arm)
    with store.batch():
        store.preflight()
        need(not any(arm.state_dir.iterdir()))
        fd = os.open(arm.state_dir/"single-use.lock",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        os.close(fd)
        boundary = RevenueBoundary(arm,store,values)
        access._manual_fields_cache = None
        try:
            with qualifier.local_admission(boundary):
                result = iiko_sales.fetch_card_sales_range(
                    arm.card,*arm.days,opener=boundary,with_metrics=False,
                    with_channel_checks=False,stop_on_throttle=True,combined_channel_report=False)
                need(not boundary.failed and boundary.calls == len(FOUR))
                return stage(arm,result,store.final())
        finally:
            admission._TOKENS.clear()
            access._manual_fields_cache = None
            boundary.values.clear()
