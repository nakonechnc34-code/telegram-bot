"""Actual Sales entry point, disposable PG role + mock opener. Never network."""
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError
from uuid import uuid4

import psycopg2
from psycopg2.extensions import parse_dsn
import pytest

from scripts import check_iiko_sales_access as access
from utils import iiko_shared_admission as admission
from utils.iiko_shared_admission_core import METHODS
from utils.stoplists_outbox_fixture import FixtureStore, FLAG

DSN=os.getenv("STOPLIST_OUTBOX_TEST_DSN")
pytestmark=pytest.mark.skipif(not DSN or os.getenv(FLAG)!="1",reason="isolated fixture only")
VALUES={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-only"}
KEY="fixture-qualification-key-not-production-12345"
TOKEN="fixture-token"


class Response:
    def __init__(self,data):
        self.body=json.dumps(data).encode()
        self.headers=Message()
        self.headers["Content-Type"]="application/json"
    def __enter__(self):
        return self
    def __exit__(self,*args):
        return False
    def read(self,n):
        return self.body[:n]


class Opener:
    def __init__(self):
        self.paths=[]
        self.lock=Lock()
        self.limited=False
    def open(self,request,timeout):
        path=request.full_url.split("https://api-ru.iiko.services",1)[1]
        with self.lock:
            self.paths.append(path)
        if self.limited:
            hdr=Message()
            hdr["Retry-After"]="70"
            raise HTTPError(request.full_url,429,"fixture",hdr,BytesIO(b""))
        return Response({"token":TOKEN} if path=="/api/v2/access_token" else {"ok":True})


@pytest.fixture
def live_lab(monkeypatch):
    fixture=FixtureStore(DSN)
    a,rev=uuid4(),uuid4()
    cfg=parse_dsn(DSN)
    with fixture.transaction() as cur:
        cur.execute("""CREATE ROLE wokker_iiko_gate_owner NOLOGIN;
            CREATE ROLE wokker_iiko_gate_runtime LOGIN PASSWORD 'fixture_only_gate_password'""")
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/iiko-shared-admission-review-only.sql").read_text())
        cur.execute("SET LOCAL ROLE wokker_iiko_gate_owner")
        cur.execute("""INSERT INTO wokker_iiko_admission.account
            (account,revision,active,credential_fingerprint,owner_verified,shared_verified,
             account_seconds,bucket_seconds,lease_seconds,ledger_limit)
            VALUES(%s,%s,TRUE,%s,TRUE,TRUE,2,30,30,10000)""",
                    (str(a),str(rev),admission.credential_fingerprint(VALUES,KEY)))
        for bucket in set(METHODS.values()):
            cur.execute("INSERT INTO wokker_iiko_admission.method(account,bucket) VALUES(%s,%s)",(str(a),bucket))
    dsn=f"host=127.0.0.1 port=5432 dbname={cfg['dbname']} user=wokker_iiko_gate_runtime password=fixture_only_gate_password"
    verified_dsn=dsn+" sslmode=verify-full"
    real_connect=psycopg2.connect
    # CI PG service has no configured TLS authority. Only this exact disposable
    # role DSN is substituted inside the mocked driver connection; real API never called.
    def connect(value,*args,**kwargs):
        return real_connect(dsn if value==verified_dsn else value,*args,**kwargs)
    monkeypatch.setattr(admission.psycopg2,"connect",connect)
    for k,v in access.CREDENTIALS:
        monkeypatch.setenv(v,VALUES[k])
    for name,value in {
        admission.FLAG:"1","WOKKER_IIKO_SHARED_ADMISSION_SCOPE":str(a),
        "WOKKER_IIKO_SHARED_ADMISSION_REVISION":str(rev),"WOKKER_IIKO_SHARED_ADMISSION_DB":cfg["dbname"],
        "WOKKER_IIKO_SHARED_ADMISSION_DSN":verified_dsn,"WOKKER_IIKO_SHARED_ADMISSION_BINDING_KEY":KEY,
    }.items():
        monkeypatch.setenv(name,value)
    monkeypatch.delenv("WOKKER_IIKO_ACCOUNT_HOLD_ENABLED",raising=False)
    yield fixture
    with fixture.transaction() as cur:
        cur.execute("DROP SCHEMA wokker_iiko_admission CASCADE; DROP ROLE wokker_iiko_gate_runtime; DROP ROLE wokker_iiko_gate_owner")


def reset_budget(fixture):
    # Only disposable fixture clock simulation; no production mechanism.
    with fixture.transaction() as cur:
        cur.execute("UPDATE wokker_iiko_admission.account SET not_before='-infinity'; UPDATE wokker_iiko_admission.method SET not_before='-infinity'")


def test_sales_off_preserves_legacy_and_enabled_role_path(live_lab,monkeypatch):
    opener=Opener()
    with monkeypatch.context() as m:
        m.delenv(admission.FLAG)
        assert access.iiko_request(opener,1,{},"unbound-token")=={"ok":True}
        assert opener.paths==["/api/1/organizations"]
    with pytest.raises(access.ProbeError):
        access.iiko_request(opener,1,{},"unbound-token")
    with pytest.raises(access.ProbeError):
        access.iiko_request(opener,0,{**VALUES,"apiKey":"other"})
    assert len(opener.paths)==1
    assert access.report_token(access.iiko_request(opener,0,VALUES))==TOKEN
    reset_budget(live_lab)
    def call(_):
        try:return access.iiko_request(opener,1,{},TOKEN)
        except access.ProbeError:return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(call,range(12)))
    assert results.count({"ok":True})==1
    assert opener.paths==["/api/1/organizations","/api/v2/access_token","/api/1/organizations"]
    with live_lab.transaction() as cur:
        cur.execute("SELECT state,count(*) FROM wokker_iiko_admission.attempt GROUP BY state")
        assert cur.fetchall()==[("complete",2)]


def test_sales_429_global_and_acl_fail_closed(live_lab):
    opener=Opener()
    assert access.report_token(access.iiko_request(opener,0,VALUES))==TOKEN
    reset_budget(live_lab)
    opener.limited=True
    with pytest.raises(access.ProbeHTTPError) as err:
        access.iiko_request(opener,1,{},TOKEN)
    assert err.value.status==429
    with live_lab.transaction() as cur:
        cur.execute("""SELECT not_before>=clock_timestamp()+interval '69 seconds',owner IS NULL
            FROM wokker_iiko_admission.account""")
        assert cur.fetchone()==(True,True)
    with pytest.raises(access.ProbeError):
        access.iiko_request(opener,5,{},TOKEN)
    assert len(opener.paths)==2
    reset_budget(live_lab)
    with live_lab.transaction() as cur:
        cur.execute("GRANT UPDATE(active) ON wokker_iiko_admission.account TO wokker_iiko_gate_runtime")
    with pytest.raises(access.ProbeError):
        access.iiko_request(opener,1,{},TOKEN)
    assert len(opener.paths)==2
