"""Isolated PostgreSQL rehearsal of the unwired Sales read guard (no provider)."""
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import os

import psycopg2
from psycopg2 import sql
import pytest

from utils import sales_iiko_read_guard as guard


def test_default_off_never_touches_database():
    class Forbidden:
        def execute(self,*args,**kwargs):
            raise AssertionError("disabled guard must not touch the database")
    assert guard.claim(Forbidden(),uuid4(),uuid4(),uuid4(),"preview")==("disabled",None)
    assert guard.claim(Forbidden(),uuid4(),uuid4(),uuid4(),"background",enabled="1")==("disabled",None)


@pytest.fixture
def isolated_guard():
    dsn=os.getenv("SALES_TEST_DSN")
    if not dsn:
        pytest.skip("requires disposable Sales PostgreSQL")
    url=urlsplit(dsn)
    assert url.scheme=="postgresql" and url.hostname=="127.0.0.1" and url.path=="/sales_test"
    schema="sales_guard_"+uuid4().hex
    scope=uuid4()
    setup=psycopg2.connect(dsn)
    if os.getenv("SALES_GUARD_EXPECT_PG17")=="1":
        assert 170000<=setup.server_version<180000
    setup.autocommit=True
    with setup.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))

    @contextmanager
    def transaction():
        conn=psycopg2.connect(dsn)
        try:
            with conn,conn.cursor() as cur:
                cur.execute(sql.SQL("SET LOCAL search_path TO {},pg_catalog").format(sql.Identifier(schema)))
                cur.execute("SET LOCAL statement_timeout='5s'")
                yield cur
        finally:
            conn.close()

    try:
        with transaction() as cur:
            # Only the columns consumed by the draft; no working data.
            cur.execute("CREATE TABLE sales_iiko_schedule(state text,next_attempt timestamptz)")
            cur.execute("CREATE TABLE wokker_iiko_account_hold(scope uuid PRIMARY KEY,not_before timestamptz)")
            draft=Path(__file__).resolve().parents[1]/"docs/sql/wokker-sales-iiko-read-guard.sql"
            cur.execute(draft.read_text())
            cur.execute("INSERT INTO wokker_sales_iiko_read_scope(scope) VALUES(%s)",(str(scope),))
            cur.execute("INSERT INTO wokker_iiko_account_hold VALUES(%s,'-infinity')",(str(scope),))
        yield transaction,scope
    finally:
        try:
            with setup.cursor() as cur:
                cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        finally:
            setup.close()


def grant(cur,scope,kind,token=None,owner=None):
    token=token or uuid4()
    owner=owner or uuid4()
    decision,deadline=guard.claim(cur,scope,token,owner,kind,enabled=True)
    return decision,deadline,token,owner


def test_exclusive_preview_is_atomic_before_and_after_commit(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        status,deadline,token,owner=grant(cur,scope,"preview")
        assert status=="granted" and deadline is not None
        # A concurrent worker cannot see a half-committed reservation as free.
        with tx() as other:
            assert grant(other,scope,"background")[0]=="unavailable"
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="busy"
        assert grant(cur,scope,"preview")[0]=="busy"
        assert guard.finish_proven(cur,scope,token,uuid4(),proof="joined") is False
        assert guard.finish_proven(cur,scope,token,owner,proof="joined") is True
        assert guard.finish_proven(cur,scope,token,owner,proof="joined") is False
        assert grant(cur,scope,"preview",token,owner)[0]=="consumed"
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="granted"


def test_two_background_slots_do_not_admit_preview_or_third_slot(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        a=grant(cur,scope,"background")
        b=grant(cur,scope,"background")
        assert a[0]==b[0]=="granted"
        assert grant(cur,scope,"background")[0]=="busy"
        assert grant(cur,scope,"preview")[0]=="busy"
        assert guard.finish_proven(cur,scope,a[2],a[3],proof="joined")
        assert grant(cur,scope,"preview")[0]=="busy"
        assert guard.finish_proven(cur,scope,b[2],b[3],proof="joined")
    with tx() as cur:
        assert grant(cur,scope,"preview")[0]=="granted"


@pytest.mark.parametrize("kind",["preview","background"])
def test_account_and_global_rate_pause_are_authoritative(isolated_guard,kind):
    tx,scope=isolated_guard
    with tx() as cur:
        cur.execute("INSERT INTO sales_iiko_schedule VALUES('rate_limited',clock_timestamp()+interval '60 seconds')")
        assert grant(cur,scope,kind)[0]=="paused"
        cur.execute("UPDATE sales_iiko_schedule SET next_attempt=clock_timestamp()-interval '1 second'")
        cur.execute("UPDATE wokker_iiko_account_hold SET not_before='infinity' WHERE scope=%s",(str(scope),))
        assert grant(cur,scope,kind)[0]=="paused"
        cur.execute("DELETE FROM wokker_iiko_account_hold WHERE scope=%s",(str(scope),))
        assert grant(cur,scope,kind)[0]=="unavailable"
        cur.execute("INSERT INTO wokker_iiko_account_hold VALUES(%s,'-infinity')",(str(scope),))
        assert grant(cur,scope,kind)[0]=="granted"
        # The guard never rewrites the pre-existing scheduler or hold.
        cur.execute("SELECT state FROM sales_iiko_schedule")
        assert cur.fetchall()==[("rate_limited",)]


def test_expired_running_schedule_is_not_termination_proof(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        cur.execute("INSERT INTO sales_iiko_schedule VALUES('running',clock_timestamp()-interval '2 minutes')")
        assert grant(cur,scope,"preview")[0]=="busy"
        cur.execute("SELECT state FROM sales_iiko_schedule")
        assert cur.fetchone()==("running",)
        # Explicit fixture simulates a separate, verified worker completion.
        cur.execute("UPDATE sales_iiko_schedule SET state='unchanged'")
        assert grant(cur,scope,"preview")[0]=="granted"


@pytest.mark.parametrize("first_kind",["preview","background"])
def test_expiration_without_join_is_uncertain_not_an_automatic_takeover(isolated_guard,first_kind):
    tx,scope=isolated_guard
    with tx() as cur:
        status,deadline,token,owner=grant(cur,scope,first_kind)
        assert status=="granted"
        cur.execute("SELECT extract(epoch FROM(deadline-admitted_at)) FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()[0]==58
    # Another observer sees the time boundary pass. No real wait or HTTP.
    with tx() as cur:
        cur.execute("UPDATE wokker_sales_iiko_read_scope SET observed_at=%s+interval '1 second' WHERE scope=%s",
                    (deadline,str(scope)))
        assert grant(cur,scope,"preview")[0]=="uncertain"
        assert grant(cur,scope,"background")[0]=="uncertain"
        cur.execute("SELECT state,deadline FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()==("uncertain",deadline)
        assert guard.finish_proven(cur,scope,token,owner,proof="outer_timeout") is False
        assert guard.finish_proven(cur,scope,token,uuid4(),proof="joined") is False
        # Trusted caller can now provide actual synthetic termination proof.
        assert guard.finish_proven(cur,scope,token,owner,proof="joined")
    with tx() as cur:
        assert grant(cur,scope,first_kind,token,owner)[0]=="consumed"
        assert grant(cur,scope,"preview")[0]=="granted"


def test_explicit_unknown_never_retries_and_exact_retirement_can_release(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        _,deadline,token,owner=grant(cur,scope,"preview")
        assert guard.finish_proven(cur,scope,token,owner,proof="owner_retired") is False
        assert guard.mark_uncertain(cur,scope,token,uuid4()) is False
        assert guard.mark_uncertain(cur,scope,token,owner) is True
        assert guard.mark_uncertain(cur,scope,token,owner) is True
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="uncertain"
        assert grant(cur,scope,"preview")[0]=="uncertain"
        cur.execute("SELECT deadline FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()[0]==deadline
        assert guard.finish_proven(cur,scope,token,uuid4(),proof="owner_retired") is False
        # Synthetic independent proof of exact process retirement. No runtime
        # entry point exists that can manufacture this proof from a timeout.
        assert guard.finish_proven(cur,scope,token,owner,proof="owner_retired")
        assert grant(cur,scope,"preview",token,owner)[0]=="consumed"
        assert grant(cur,scope,"preview")[0]=="granted"


def test_committed_permit_not_started_has_explicit_terminal_receipt(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        status,_,token,owner=grant(cur,scope,"preview")
        assert status=="granted"
    with tx() as cur:
        assert guard.finish_proven(cur,scope,token,owner,proof="not_started")
        assert grant(cur,scope,"preview",token,owner)[0]=="consumed"
        cur.execute("SELECT state,terminal_proof FROM wokker_sales_iiko_read_permit")
        assert cur.fetchone()==("terminal","not_started")


def test_draft_provisions_no_public_api_policy_or_public_grant(isolated_guard):
    tx,scope=isolated_guard
    with tx() as cur:
        cur.execute("""
            SELECT relrowsecurity,NOT EXISTS(
              SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
              WHERE a.grantee=0
            )
            FROM pg_class c
            WHERE c.oid IN ('wokker_sales_iiko_read_scope'::regclass,'wokker_sales_iiko_read_permit'::regclass)
        """)
        assert cur.fetchall()==[(True,True),(True,True)]


# Only a loopback synthetic HTTP server; never use iiko host, credentials,
# existing restaurant data or external requests.
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

from utils.sales_iiko_supervised_read import CompleteResponse, supervise_read


@contextmanager
def local_response(*, hold=None, truncated=False, status=200):
    entered,finished=Event(),Event()
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            entered.set()
            try:
                if hold is not None:
                    assert hold.wait(3)
                self.send_response(status)
                self.send_header("Content-Length","10" if truncated else "2")
                if status==429:
                    self.send_header("Retry-After","60")
                self.end_headers()
                self.wfile.write(b"{}")
            except (BrokenPipeError,ConnectionResetError):
                pass
            finally:
                finished.set()
        def log_message(self,*args):
            pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    loop=Thread(target=lambda:server.serve_forever(poll_interval=0.01),daemon=True)
    loop.start()
    try:
        yield server.server_port,entered,finished,requests
    finally:
        if hold is not None:
            hold.set()
        server.shutdown()
        loop.join()
        server.server_close()


def full_local_read(port,*,on_pause=None):
    connection=HTTPConnection("127.0.0.1",port,timeout=2)
    try:
        connection.request("GET","/synthetic")
        with connection.getresponse() as response:
            payload=response.read()  # raises IncompleteRead for partial body
            assert payload==b"{}"
            if response.status==429:
                assert response.getheader("Retry-After")=="60" and on_pause is not None
                on_pause()
            return CompleteResponse(response.status)
    finally:
        connection.close()


def callbacks(tx,scope,token,owner):
    def admit():
        with tx() as cur:
            result=grant(cur,scope,"preview",token,owner)[0]
        return result  # positive grant only after durable commit
    def finish(proof):
        with tx() as cur:
            result=guard.finish_proven(cur,scope,token,owner,proof=proof)
        return result
    def uncertain():
        with tx() as cur:
            return guard.mark_uncertain(cur,scope,token,owner)
    return dict(admit=admit,finish=finish,uncertain=uncertain)


def test_supervised_join_and_full_http_response_consumes_exact_token(isolated_guard):
    tx,scope=isolated_guard
    token,owner=uuid4(),uuid4()
    with local_response() as (port,entered,finished,requests):
        def read():
            with tx() as cur:
                assert grant(cur,scope,"background")[0]=="busy"
            return full_local_read(port)
        result=supervise_read(**callbacks(tx,scope,token,owner),read=read,timeout=3,enabled=True)
        assert result.status=="complete" and result.value==200
        assert entered.is_set() and finished.wait(2)
        assert requests==["/synthetic"]
        assert supervise_read(**callbacks(tx,scope,token,owner),read=read,
                              timeout=3,enabled=True).status=="consumed"
        assert requests==["/synthetic"]
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="granted"


@pytest.mark.parametrize("reason",["timeout","cancelled"])
def test_supervised_late_http_cannot_release_or_retry(isolated_guard,reason):
    tx,scope=isolated_guard
    token,owner=uuid4(),uuid4()
    allow=Event()
    cancel=Event()
    with local_response(hold=allow) as (port,entered,finished,requests):
        if reason=="cancelled":
            def cancel_after_request():
                if entered.wait(2):
                    cancel.set()
            canceller=Thread(target=cancel_after_request,daemon=True)
            canceller.start()
        result=supervise_read(**callbacks(tx,scope,token,owner),read=lambda:full_local_read(port),
                              timeout=1 if reason=="timeout" else 3,cancelled=cancel,enabled=True)
        if reason=="cancelled":
            canceller.join(3)
        assert result.status=="uncertain" and entered.is_set()
        with tx() as cur:
            assert grant(cur,scope,"background")[0]=="uncertain"
        allow.set()
        assert finished.wait(2)
        # Even a late complete response cannot release this durable permit.
        with tx() as cur:
            assert grant(cur,scope,"preview")[0]=="uncertain"
            assert grant(cur,scope,"background")[0]=="uncertain"
        assert requests==["/synthetic"]


def test_supervised_partial_body_is_unknown_even_after_join(isolated_guard):
    tx,scope=isolated_guard
    token,owner=uuid4(),uuid4()
    with local_response(truncated=True) as (port,_,__,requests):
        result=supervise_read(**callbacks(tx,scope,token,owner),read=lambda:full_local_read(port),
                              timeout=3,enabled=True)
        assert result.status=="uncertain" and requests==["/synthetic"]
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="uncertain"


def test_supervised_429_respects_existing_pause_without_replay(isolated_guard):
    tx,scope=isolated_guard
    token,owner=uuid4(),uuid4()
    def report_pause():
        with tx() as cur:
            cur.execute("UPDATE wokker_iiko_account_hold SET not_before=clock_timestamp()+interval '60 seconds'")
    with local_response(status=429) as (port,_,__,requests):
        read=lambda:full_local_read(port,on_pause=report_pause)
        result=supervise_read(**callbacks(tx,scope,token,owner),read=read,timeout=3,enabled=True)
        assert result.status=="complete" and result.value==429
        assert supervise_read(**callbacks(tx,scope,uuid4(),uuid4()),read=read,
                              timeout=3,enabled=True).status=="paused"
        assert requests==["/synthetic"]


def test_supervised_lost_grant_or_settlement_never_retries(isolated_guard):
    tx,scope=isolated_guard
    token,owner=uuid4(),uuid4()
    calls=callbacks(tx,scope,token,owner)
    def admit_lost():
        assert calls["admit"]()=="granted"
        raise ConnectionError
    unexpected=[]
    def never():
        unexpected.append(True)
        pytest.fail("unconfirmed admission must never start provider")
    assert supervise_read(admit=admit_lost,read=never,finish=calls["finish"],
                          uncertain=calls["uncertain"],timeout=3,enabled=True).status=="uncertain"
    assert unexpected==[]
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="uncertain"
    # Separate token after explicit synthetic not-started proof.
    assert calls["finish"]("not_started")
    token,owner=uuid4(),uuid4()
    calls=callbacks(tx,scope,token,owner)
    def no_settlement(_):
        raise ConnectionError
    with local_response() as (port,_,__,requests):
        assert supervise_read(admit=calls["admit"],read=lambda:full_local_read(port),
                              finish=no_settlement,uncertain=calls["uncertain"],
                              timeout=3,enabled=True).status=="uncertain"
        assert requests==["/synthetic"]
    with tx() as cur:
        assert grant(cur,scope,"background")[0]=="uncertain"


def test_supervised_default_off_invokes_nothing():
    def forbidden(*args):
        pytest.fail("OFF must invoke nothing")
    assert supervise_read(admit=forbidden,read=forbidden,finish=forbidden,
                          uncertain=forbidden,timeout=3).status=="disabled"

# New narrow proof of the actual iiko_request + Sales closed-day parser path,
# not another generic HTTP marker. All traffic is confined to local fixture.
from utils.sales_iiko_preview_witness import matched_closed_day_response
from scripts import check_iiko_sales_access as sales_access
from utils import iiko_sales as sales_parser


@contextmanager
def actual_preview_fixture(monkeypatch, scenario):
    import json
    import urllib.request
    from datetime import date

    day = date(2026, 12, 26)
    rms = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
    name, code = "Синтетический ресторан", "01"
    labels = [(sales_parser.DAY_FIELD, "Учётный день"),
              (sales_parser.DEPARTMENT_ID, "Подразделение"),
              (sales_parser.NET_FIELD, "Выручка"),
              ("Hour", "Час открытия"), ("Payment", "Способ оплаты"),
              ("Checks", "Количество чеков"), ("Discounts", "Сумма скидок")]
    columns = [{"name": field, "displayName": label, "canGroup": True,
                "canFilter": True, "canAggregate": True} for field, label in labels]
    requests = []
    reports = []

    def group(hour):
        return {sales_parser.DAY_FIELD: day.isoformat(), sales_parser.DEPARTMENT_ID: rms, "Hour": hour}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            path = self.path
            requests.append(path)
            status = 200
            extra = 0
            if path == sales_access.CHECKS[0][0]:
                value = {"token": "synthetic-only"}
                assert body == {}
            elif path == sales_access.CHECKS[4][0]:
                value = [{"children": [{"type": "DEPARTMENT", "name": name, "code": code, "iikoUid": rms}]}]
            elif path == sales_access.CHECKS[2][0]:
                value = columns
            else:
                assert path == sales_access.CHECKS[3][0]
                reports.append(body["aggregateFields"])
                # Actual scope and independent reports, not a canned matched result.
                assert body["filters"][0]["from"] == day.isoformat()
                assert body["filters"][1] == {"name": sales_parser.DEPARTMENT_ID,
                                      "filterType": "IncludeValues", "values": [rms]}
                if scenario == "throttle":
                    status, value = 429, {}
                elif "Payment" in body["groupByRowFields"]:
                    groups = [(10, "Cash", 100, 2), (10, "Card", -10, 1), (21, "Cash", 30, 1)]
                    rows = [{**group(hour), "Payment": payment, sales_parser.NET_FIELD: amount,
                             **({"Checks": checks} if "Checks" in body["aggregateFields"] else {})}
                            for hour, payment, amount, checks in groups]
                    value = {"data": rows}
                    if scenario == "truncated" and len(reports) == 3:
                        # Complete valid JSON prefix; declared HTTP length is longer.
                        extra = 7
                    if scenario == "mismatch" and len(reports) == 3:
                        rows[0][sales_parser.NET_FIELD] = 105
                else:
                    value = {"data": [{**group(10), sales_parser.NET_FIELD: 90, "Checks": 3, "Discounts": 4},
                                      {**group(21), sales_parser.NET_FIELD: 30, "Checks": 1, "Discounts": 2}]}
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data) + extra))
            if status == 429:
                self.send_header("Retry-After", "60")
            self.end_headers()
            self.wfile.write(data)
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    loop = Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    loop.start()
    try:
        monkeypatch.setattr(sales_access, "ORIGIN", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setattr(sales_access, "credentials", lambda **kw: {})
        monkeypatch.setattr(sales_access, "cached_manual_report_columns", lambda values: None)
        monkeypatch.delenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED", raising=False)
        # Disable external proxies for the loopback fixture only.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), sales_access.NoRedirect())
        yield (lambda: matched_closed_day_response(name, code, day, opener=opener, enabled=True)), requests, reports
    finally:
        server.shutdown()
        loop.join()
        server.server_close()


@pytest.mark.parametrize("scenario", ["valid", "truncated", "mismatch", "throttle"])
def test_actual_closed_day_parser_and_full_transport_witness(isolated_guard, monkeypatch, scenario):
    tx, scope = isolated_guard
    token, owner = uuid4(), uuid4()
    with actual_preview_fixture(monkeypatch, scenario) as (read, requests, reports):
        outcome = supervise_read(**callbacks(tx, scope, token, owner), read=read,
                                 timeout=15, enabled=True)
        assert requests[:3] == [sales_access.CHECKS[i][0] for i in [0, 4, 2]]
        if scenario == "valid":
            assert outcome.status == "complete"
            assert outcome.value["verified_checks"] == 4
            assert outcome.value["verified_payment_rows"] == 3
        else:
            assert outcome.status == "uncertain"
        assert len(reports) == (1 if scenario == "throttle" else 3)
        assert len(requests) == 3 + len(reports)
        with tx() as cur:
            assert grant(cur, scope, "background")[0] == ("granted" if scenario == "valid" else "uncertain")
        before = list(requests)
        assert supervise_read(**callbacks(tx, scope, token, owner), read=read,
                              timeout=15, enabled=True).status == "consumed"
        assert requests == before
