"""Actual Sales entry point, disposable PG role + mock opener. Never network."""
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from io import BytesIO
import json
import os
from pathlib import Path
from threading import Lock,Event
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
    verified_dsn=dsn.replace("host=127.0.0.1","host=db.abcdefghijklmnopqrst.supabase.co")+" sslmode=verify-full"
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
    # Keep one HTTP explicitly in flight: short *post-completion* cooldown
    # waiting is allowed, but simultaneous contender must not start HTTP.
    started,release=Event(),Event()
    original=opener.open
    def bounded_open(request,timeout):
        started.set()
        if not release.wait(10):
            raise RuntimeError("fixture timeout")
        return original(request,timeout)
    opener.open=bounded_open
    with ThreadPoolExecutor(max_workers=8) as pool:
        first=pool.submit(call,0)
        assert started.wait(5)
        try:
            contenders=list(pool.map(call,range(1,12)))
            assert contenders==[None]*11
        finally:
            release.set()
        assert first.result()=={"ok":True}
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


def _roster_env(monkeypatch,source):
    from tests.test_iiko_roster_pilot import ENV
    values={"WOKKER_IIKO_ROSTER_ATTENDANCE_APP_ID":VALUES["appId"],
            "WOKKER_IIKO_ROSTER_ATTENDANCE_CLIENT_SECRET":VALUES["clientSecret"],
            "WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY":VALUES["apiKey"]}
    for k,v in values.items():
        monkeypatch.setenv(k,v)
    return {**ENV,**source,**values}


def test_async_pilot_network_actual_entries_and_off(live_lab,monkeypatch):
    import asyncio
    from tests.test_iiko_roster_pilot import NOW,FakeSession,auth,page,attendance,_network_env
    from utils.iiko_roster_pilot import read_pilot_attendance
    from utils.iiko_roster_network import read_network_attendance
    env=_roster_env(monkeypatch,_network_env())
    with monkeypatch.context() as m:
        m.delenv(admission.FLAG)
        fake=FakeSession(auth(),page())
        assert asyncio.run(read_pilot_attendance(restaurant_key="alpha",employee_user_id=41,
                        environ=env,clock=lambda:NOW,_session_factory=fake)).state(NOW)=="empty"
        assert len(fake.calls)==2
    # Real guarded auth→attendance uses bounded non-blocking preclaim pacing.
    p=FakeSession(auth(),page([attendance()]))
    snapshot=asyncio.run(read_pilot_attendance(restaurant_key="alpha",employee_user_id=41,
                    environ=env,clock=lambda:NOW,_session_factory=p))
    assert snapshot is not None and snapshot.state(NOW)=="ready" and len(p.calls)==2
    reset_budget(live_lab)
    n=FakeSession(auth(),page([attendance()]))
    snapshot=asyncio.run(read_network_attendance(restaurant_key="alpha",authorized_user_ids=(41,),
                    environ=env,clock=lambda:NOW,_session_factory=n))
    assert snapshot is not None and snapshot.state(NOW)=="ready" and len(n.calls)==2
    assert n.calls[1][1]["json"]["employeeIds"]==[attendance()["employeeId"]]
    reset_budget(live_lab)
    # Distinct credentials are not assumed to be the same account.
    monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY","other-account")
    bad=FakeSession()
    assert asyncio.run(read_pilot_attendance(restaurant_key="alpha",employee_user_id=41,
                    environ={**env,"WOKKER_IIKO_ROSTER_ATTENDANCE_API_KEY":"other-account"},
                    clock=lambda:NOW,_session_factory=bad)) is None
    assert not bad.calls
    with live_lab.transaction() as cur:
        cur.execute("SELECT lane,count(*) FROM wokker_iiko_admission.attempt GROUP BY lane")
        assert cur.fetchall()==[("roster",4)]


def test_sync_async_single_lease_and_cancel_holds(live_lab,monkeypatch):
    import asyncio
    from tests.test_iiko_roster_pilot import FakeSession,FakeResponse,page
    from utils.iiko_roster_pilot import _json_post,_ATTENDANCE_PATH
    _roster_env(monkeypatch,{})
    opener=Opener()
    assert access.report_token(access.iiko_request(opener,0,VALUES))==TOKEN
    reset_budget(live_lab)

    async def concurrent():
        started=asyncio.Event()
        release=asyncio.Event()
        class BlockingResponse(FakeResponse):
            async def __aenter__(self):
                started.set()
                await release.wait()
                return self
        fake=FakeSession(BlockingResponse({"totalCount":0,"offset":0,"items":[]}))
        task=asyncio.create_task(_json_post(fake,_ATTENDANCE_PATH,{},TOKEN))
        await asyncio.wait_for(started.wait(),5)
        try:
            # Existing synchronous Sales transport must observe same PG lease.
            with pytest.raises(access.ProbeError):
                await asyncio.to_thread(access.iiko_request,opener,1,{},TOKEN)
            assert len(opener.paths)==1 and len(fake.calls)==1
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()
    asyncio.run(concurrent())
    with live_lab.transaction() as cur:
        cur.execute("SELECT held, owner IS NOT NULL FROM wokker_iiko_admission.account")
        assert cur.fetchone()==(True,True)
        cur.execute("SELECT lane,state FROM wokker_iiko_admission.attempt ORDER BY lane")
        assert cur.fetchall()==[("roster","uncertain"),("sales","complete")]
    with pytest.raises(access.ProbeError):
        access.iiko_request(opener,1,{},TOKEN)
    assert len(opener.paths)==1

def _cloud_env(fixture,monkeypatch):
    from utils import iiko_stoplists_cloud as cloud
    from tests.test_iiko_stoplists_adapter import ORGS,SCOPES,T
    from datetime import timedelta
    raw=json.dumps({"organizations":ORGS,"groups":[[x.organization_id,x.terminal_group_id] for x in SCOPES],
                    "valid_until":(T+timedelta(days=1)).isoformat()})
    login="fixture-distinct-cloud-login"
    fp,pfp=cloud.fingerprints(login,raw,KEY)
    with fixture.transaction() as cur:
        cur.execute("""UPDATE wokker_iiko_admission.account
             SET cloud_credential_fingerprint=%s,cloud_plan_fingerprint=%s,cloud_owner_verified=TRUE,
                 account_seconds=1,bucket_seconds=1""",(fp,pfp))
    monkeypatch.setenv(cloud.FLAG,"1")
    monkeypatch.setenv(cloud.PLAN_ENV,raw)
    monkeypatch.setenv(cloud.KEY_ENV,login)
    return login,T


class CloudResponse:
    def __init__(self,status,body=None):
        self.status=status
        self.headers={"Content-Type":"application/json","Retry-After":"70"}
        self.body=json.dumps(body).encode()
        self.content=self
    async def __aenter__(self):return self
    async def __aexit__(self,*args):return False
    async def iter_chunked(self,n):
        yield self.body


class CloudSession:
    def __init__(self,fail=None,stop_payload=None,group_payload=None,alive_payload=None):
        self.calls=[]
        self.fail=fail
        self.stop_payload=stop_payload
        self.group_payload=group_payload
        self.alive_payload=alive_payload
    def __call__(self,**kwargs):
        assert kwargs["trust_env"] is False and kwargs["auto_decompress"] is False
        return self
    async def __aenter__(self):return self
    async def __aexit__(self,*args):return False
    def post(self,url,**kwargs):
        from utils import iiko_stoplists_cloud as cloud
        from tests.test_iiko_stoplists_adapter import org_response,group_response,alive_response,stops_response
        path=url.removeprefix(cloud.ROOT)
        assert kwargs["allow_redirects"] is False
        self.calls.append((path,kwargs))
        if self.fail and path==self.fail[0]:
            return CloudResponse(self.fail[1],{})
        mapping={cloud.AUTH:{"token":"cloud-token"},cloud.AUTH_V2:{"token":"cloud-token"},
                 "/api/1/organizations":org_response(),
                 "/api/1/terminal_groups":group_response() if self.group_payload is None else self.group_payload,
                 "/api/1/terminal_groups/is_alive":alive_response() if self.alive_payload is None else self.alive_payload,
                 "/api/1/stop_lists":stops_response() if self.stop_payload is None else self.stop_payload}
        return CloudResponse(200,mapping[path])


def test_cloud_one_batch_eighteen_and_owner_scope(live_lab,monkeypatch):
    import asyncio
    from utils import iiko_stoplists_cloud as cloud
    login,now=_cloud_env(live_lab,monkeypatch)
    fake=CloudSession()
    with monkeypatch.context() as m:
        m.delenv(cloud.FLAG)
        assert asyncio.run(cloud.preflight(clock=lambda:now,_session_factory=fake))["status"]=="disabled"
    assert not fake.calls
    with monkeypatch.context() as m:
        m.setenv(cloud.KEY_ENV,"different-cloud-login")
        assert asyncio.run(cloud.preflight(clock=lambda:now,_session_factory=fake))["status"]=="cloud_scope_unqualified"
    with monkeypatch.context() as m:
        m.setenv(cloud.PLAN_ENV,os.getenv(cloud.PLAN_ENV)+" ")
        assert asyncio.run(cloud.preflight(clock=lambda:now,_session_factory=fake))["status"]=="cloud_scope_unqualified"
    assert not fake.calls
    report=asyncio.run(cloud.preflight(clock=lambda:now,_session_factory=fake))
    assert report=={"status":"freshness_unverified","expected_groups":18,"candidate_groups":18,"freshness_proven":0}
    assert [p for p,k in fake.calls]==[cloud.AUTH]+[m.value for m in cloud.source.Method]
    assert fake.calls[0][1]["json"]=={"apiLogin":login}
    assert "Authorization" not in fake.calls[0][1]["headers"]
    assert all(k["headers"]["Authorization"]=="Bearer cloud-token" for p,k in fake.calls[1:])
    assert len(fake.calls[-1][1]["json"]["terminalGroupsIds"])==18
    with live_lab.transaction() as cur:
        cur.execute("SELECT lane,state,count(*) FROM wokker_iiko_admission.attempt GROUP BY lane,state")
        assert cur.fetchall()==[("stoplists","complete",5)]


@pytest.mark.parametrize("status,expected,held",[(429,"rate_limited",False),(500,"unavailable",True)])
def test_cloud_error_holds_all_consumers_and_no_retry(live_lab,monkeypatch,status,expected,held):
    import asyncio
    from utils import iiko_stoplists_cloud as cloud
    _,now=_cloud_env(live_lab,monkeypatch)
    fake=CloudSession(("/api/1/organizations",status))
    report=asyncio.run(cloud.preflight(clock=lambda:now,_session_factory=fake))
    assert report["status"]==expected
    assert len(fake.calls)==2
    with live_lab.transaction() as cur:
        cur.execute("SELECT held, owner IS NOT NULL,not_before>clock_timestamp() FROM wokker_iiko_admission.account")
        assert cur.fetchone()==(held,held,True)
    opener=Opener()
    with pytest.raises(access.ProbeError):
        access.iiko_request(opener,0,VALUES)
    assert not opener.paths


def test_cloud_one_five_call_batch_feeds_multi_route_publication(live_lab,monkeypatch):
    import asyncio
    from datetime import timedelta
    from dataclasses import replace
    from tests.test_iiko_stoplists_adapter import LABELS, SCOPES, proof
    from tests.test_stoplists_multi_route_fixture import route_set, provision, cleanup
    from utils import iiko_stoplists_cloud as cloud
    from utils.stoplists_multi_route_fixture import MultiRouteScheduler, MULTI_FLAG
    from utils.stoplists_runtime_fixture import READ_FLAG
    _,now=_cloud_env(live_lab,monkeypatch)
    fake=CloudSession()
    _,source,_,_,_,_,_=cloud._config(now)
    routes,points=route_set(source,now+timedelta(hours=12))
    routes=tuple(replace(r,plan={**r.plan,"time":"00:00","days":list(range(1,8))}) for r in routes)
    with live_lab.transaction() as cur:
        cur.execute((Path(__file__).resolve().parents[1]/"docs/sql/stoplists-outbox-review-only.sql").read_text())
    provision(live_lab,source,routes,points)
    try:
        monkeypatch.setenv(MULTI_FLAG,"1")
        monkeypatch.setenv(READ_FLAG,"1")
        scheduler=MultiRouteScheduler(live_lab)
        claim=scheduler.claim_poll(routes,points,source,now)
        assert claim is not None
        assert scheduler.claim_poll(routes,points,source,now) is None
        batch=asyncio.run(cloud.acquire(clock=lambda:now,_session_factory=fake))
        assert batch.status=="freshness_unverified" and batch.freshness_proven==0
        assert batch.snapshot.authority_plan==source
        # One provider batch for all 18 points, 2 independently configured
        # destination routes. No assumed freshness: summaries say unknown.
        assert len(scheduler.publish(routes,points,source,batch,(),LABELS,now))==2
        assert len(fake.calls)==5
        with live_lab.transaction() as cur:
            cur.execute("SELECT count(*) FROM public.stoplists_multi_fixture_state")
            assert cur.fetchone()==(0,)
        assert scheduler.publish(routes,points,source,batch,tuple(proof(batch.snapshot,s) for s in SCOPES),LABELS,now)==()
        with live_lab.transaction() as cur:
            cur.execute("SELECT count(*) FROM public.stoplists_multi_fixture_state")
            assert cur.fetchone()==(18,)
        assert len(fake.calls)==5
        assert scheduler.finish_poll(claim,source,now)
        assert scheduler.claim_poll(routes,points,source,now) is None
    finally:
        cleanup(live_lab)
        with live_lab.transaction() as cur:
            cur.execute("DROP TABLE public.stoplists_outbox_event_keys,public.stoplists_outbox_draft")



def test_cloud_v2_explicit_independent_grant_and_provider_only_observation(live_lab,monkeypatch):
    import asyncio
    from utils import iiko_stoplists_cloud as cloud
    from tests.test_iiko_stoplists_adapter import SCOPES,PRODUCT,stops_response,group_response,alive_response
    login,now=_cloud_env(live_lab,monkeypatch)
    raw=os.getenv(cloud.PLAN_ENV)
    values={"appId":"fixture-stoplist-app","clientSecret":"fixture-stoplist-secret",
            "apiKey":"fixture-stoplist-key"}
    monkeypatch.delenv(cloud.KEY_ENV)
    monkeypatch.setenv(cloud.AUTH_MODE_ENV,"v2")
    for k,name in cloud.V2_ENV.items():monkeypatch.setenv(name,values[k])
    # Sleeping group, explicitly offline group, and missing returned group
    # are all unknown; only explicit, valid, alive provider responses count.
    returned=SCOPES[:-3]
    rows={s:[{"productId":PRODUCT,"sizeId":None,"balance":0,"dateAdd":None}] for s in returned}
    rows[SCOPES[0]]=[]
    rows[SCOPES[1]][0]["balance"]=4
    fake=CloudSession(stop_payload=stops_response(returned,rows),
        group_payload=group_response(SCOPES[:-1],SCOPES[-1:]),
        alive_payload=alive_response(SCOPES[:-2],SCOPES[-2:-1]))
    # Legacy owner HMAC cannot authorize even the v2 auth request.
    assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))["status"]=="cloud_scope_unqualified"
    assert not fake.calls
    fp,pfp=cloud.fingerprints_v2(values,raw,KEY)
    with live_lab.transaction() as cur:
        cur.execute("""UPDATE wokker_iiko_admission.account
             SET cloud_credential_fingerprint=%s,cloud_plan_fingerprint=%s,cloud_owner_verified=TRUE""",(fp,pfp))
    for name,value in ((cloud.KEY_ENV,login),(cloud.V2_ENV["clientSecret"],"different"),
                       (cloud.AUTH_MODE_ENV,"auto"),("IIKO_CLOUD_API_KEY",values["apiKey"])):
        with monkeypatch.context() as m:
            m.setenv(name,value)
            assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))["status"]=="cloud_scope_unqualified"
        assert not fake.calls
    report=asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))
    assert report=={"status":"freshness_unverified","expected_groups":18,
        "provider_observed_at":now.isoformat(),"provider_empty_groups":1,"provider_nonempty_groups":14,
        "provider_stop_entries":13,"provider_limited_entries":1,"provider_unverified_groups":3,
        "pos_freshness_proven":0,"pos_freshness_hold_groups":18,"publication_allowed":False}
    assert [p for p,k in fake.calls]==[cloud.AUTH_V2]+[m.value for m in cloud.source.Method]
    assert fake.calls[0][1]["json"]==values and "Authorization" not in fake.calls[0][1]["headers"]
    assert fake.calls[-1][1]["json"]["returnSize"] is True
    assert len(fake.calls[-1][1]["json"]["terminalGroupsIds"])==16
    assert all(k["headers"]["Authorization"]=="Bearer cloud-token" for p,k in fake.calls[1:])
    assert not any(v in json.dumps(report) for v in values.values())
    with live_lab.transaction() as cur:
        cur.execute("SELECT lane,state,count(*) FROM wokker_iiko_admission.attempt GROUP BY lane,state")
        assert cur.fetchall()==[("stoplists","complete",5)]


def test_cloud_v2_auth_denied_does_not_fallback(live_lab,monkeypatch):
    import asyncio
    from utils import iiko_stoplists_cloud as cloud
    _,now=_cloud_env(live_lab,monkeypatch)
    values={"appId":"fixture-stoplist-app","clientSecret":"fixture-stoplist-secret",
            "apiKey":"fixture-stoplist-key"}
    fp,pfp=cloud.fingerprints_v2(values,os.getenv(cloud.PLAN_ENV),KEY)
    with live_lab.transaction() as cur:
        cur.execute("""UPDATE wokker_iiko_admission.account SET cloud_credential_fingerprint=%s,cloud_plan_fingerprint=%s""",(fp,pfp))
    monkeypatch.delenv(cloud.KEY_ENV)
    monkeypatch.setenv(cloud.AUTH_MODE_ENV,"v2")
    for k,name in cloud.V2_ENV.items():monkeypatch.setenv(name,values[k])
    fake=CloudSession((cloud.AUTH_V2,403))
    report=asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))
    assert report["status"]=="permission_denied" and report["publication_allowed"] is False
    assert [p for p,k in fake.calls]==[cloud.AUTH_V2]
    assert report["provider_observed_at"] is None



def test_provider_observation_stale_snapshot_all_hold():
    from datetime import timedelta
    from utils import iiko_stoplists_cloud as cloud
    from tests.test_iiko_stoplists_adapter import SCOPES,PLAN,CORR,T
    requested=tuple((s,dict(PLAN.organizations)[s.organization_id]) for s in SCOPES)
    snap=cloud.source.Snapshot(PLAN,CORR,T,requested,SCOPES[:1],((SCOPES[0],()),),())
    b=cloud.Batch("freshness_unverified",18,1,0,snap)
    good=cloud.provider_observation(b,now=T)
    assert good["provider_empty_groups"]==1 and good["pos_freshness_hold_groups"]==18
    stale=cloud.provider_observation(b,now=T+timedelta(minutes=3))
    assert stale["status"]=="provider_observation_unavailable"
    assert stale["provider_observed_at"] is None and stale["provider_empty_groups"]==0
    assert stale["provider_unverified_groups"]==18 and not stale["publication_allowed"]



def test_cloud_owner_preflight_off_dry_and_readonly_exact_grant(live_lab,monkeypatch):
    from utils import iiko_stoplists_cloud as cloud
    from utils import iiko_stoplists_owner_preflight as owner
    from tests.test_iiko_stoplists_adapter import ORGS
    _,now=_cloud_env(live_lab,monkeypatch)
    raw=os.getenv(cloud.PLAN_ENV)
    values={"appId":"fixture-operator-app","clientSecret":"fixture-operator-secret",
            "apiKey":"fixture-operator-key"}
    monkeypatch.delenv(cloud.KEY_ENV)
    monkeypatch.setenv(cloud.AUTH_MODE_ENV,"v2")
    monkeypatch.setenv(cloud.FLAG,"0")
    for k,name in cloud.V2_ENV.items():monkeypatch.setenv(name,values[k])
    selected=[key for _,key in ORGS]
    monkeypatch.setenv(owner.SELECTION_ENV,json.dumps(selected))
    def impossible(*args,**kwargs):pytest.fail("provider or database reached")
    monkeypatch.setattr(cloud,"acquire",impossible)
    with monkeypatch.context() as m:
        m.setattr(admission.psycopg2,"connect",impossible)
        local=owner.inspect(clock=lambda:now)
        assert local=={"status":"local_plan_matches_selection","selected_restaurants":18,
            "planned_groups":18,"local_plan_matches_selection":True,"grant_verified":False,
            "provider_permissions_verified":False,"provider_calls":0,"pos_freshness_proven":0,
            "publication_allowed":False}
        assert not any(v in json.dumps(local) for v in values.values())
        for selection,status in ((selected[:-1],"selection_mismatch"),
                                 (selected+[selected[0]],"selection_unqualified"),
                                 ([" "+selected[0]]+selected[1:],"selection_unqualified")):
            with monkeypatch.context() as narrower:
                narrower.setenv(owner.SELECTION_ENV,json.dumps(selection))
                assert owner.inspect(verify_grant=True,clock=lambda:now)["status"]==status
        with monkeypatch.context() as narrower:
            narrower.setenv(cloud.FLAG,"1")
            assert owner.inspect(verify_grant=True,clock=lambda:now)["status"]=="source_must_be_off"
        with monkeypatch.context() as narrower:
            narrower.setenv(cloud.PLAN_ENV,raw[:-1]+',"organizations":[]}')
            assert owner.inspect(verify_grant=True,clock=lambda:now)["status"]=="local_scope_unqualified"
    # Legacy credential grant must not authorize the dedicated v2 inspection.
    wrong=owner.inspect(verify_grant=True,clock=lambda:now)
    assert wrong["status"]=="cloud_scope_unqualified" and not wrong["grant_verified"]
    fp,pfp=cloud.fingerprints_v2(values,raw,KEY)
    with live_lab.transaction() as cur:
        cur.execute("""UPDATE wokker_iiko_admission.account
            SET cloud_credential_fingerprint=%s,cloud_plan_fingerprint=%s,
                cloud_owner_verified=TRUE""",(fp,pfp))
    def snapshot(cur):
        cur.execute("SELECT * FROM wokker_iiko_admission.account")
        account=cur.fetchall()
        cur.execute("SELECT * FROM wokker_iiko_admission.method ORDER BY bucket")
        methods=cur.fetchall()
        cur.execute("SELECT * FROM wokker_iiko_admission.attempt")
        return account,methods,cur.fetchall()
    # Read-only inspection must not acquire the live gate's account row lock.
    # A disposable owner transaction holds FOR UPDATE while the runtime reads.
    with live_lab.transaction() as cur:
        before=snapshot(cur)
        cur.execute("SELECT account FROM wokker_iiko_admission.account FOR UPDATE")
        verified=owner.inspect(verify_grant=True,clock=lambda:now)
        assert verified["status"]=="grant_matches" and verified["grant_verified"]
        assert verified["provider_calls"]==0 and not verified["publication_allowed"]
        assert snapshot(cur)==before
    with live_lab.transaction() as cur:
        assert snapshot(cur)==before
    with monkeypatch.context() as m:
        m.setenv(cloud.PLAN_ENV,raw+" ")
        bad=owner.inspect(verify_grant=True,clock=lambda:now)
        assert bad["status"]=="cloud_scope_unqualified" and not bad["grant_verified"]
    with live_lab.transaction() as cur:
        cur.execute("GRANT UPDATE(cloud_owner_verified) ON wokker_iiko_admission.account TO wokker_iiko_gate_runtime")
    assert owner.inspect(verify_grant=True,clock=lambda:now)["status"]=="acl_unqualified"



def test_same_company_key_explicit_three_distinct_apps_one_gate(live_lab,monkeypatch):
    import asyncio
    from utils import iiko_stoplists_cloud as cloud
    from utils.iiko_roster_pilot import _json_post,_TOKEN_PATH,_ATTENDANCE_PATH
    from tests.test_iiko_roster_pilot import FakeSession,auth,page
    _,now=_cloud_env(live_lab,monkeypatch)
    raw=os.getenv(cloud.PLAN_ENV)
    roster_values={"appId":"fixture-roster-app","clientSecret":"fixture-roster-secret","apiKey":VALUES["apiKey"]}
    source_values={"appId":"fixture-stoplist-app","clientSecret":"fixture-stoplist-secret","apiKey":VALUES["apiKey"]}
    for k,name in admission._ROSTER_CREDENTIALS.items():monkeypatch.setenv(name,roster_values[k])
    monkeypatch.delenv(cloud.KEY_ENV)
    monkeypatch.setenv(cloud.AUTH_MODE_ENV,"v2")
    for k,name in cloud.V2_ENV.items():monkeypatch.setenv(name,source_values[k])
    opener=Opener()
    fake=CloudSession()
    # Default continues to reject reuse of known company key.
    assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))["status"]=="cloud_scope_unqualified"
    assert not fake.calls
    monkeypatch.setenv(admission.COMPANY_MODE,"1")
    with monkeypatch.context() as m:
        m.delenv(admission.FLAG)
        with pytest.raises(access.ProbeError):access.iiko_request(opener,0,VALUES)
        with pytest.raises(ValueError):asyncio.run(_json_post(FakeSession(),_TOKEN_PATH,roster_values))
        assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))["status"]=="disabled"
    assert not opener.paths and not fake.calls
    # Mode set without exact owner grant cannot admit even the Sales auth.
    with pytest.raises(access.ProbeError):access.iiko_request(opener,0,VALUES)
    fp,pfp=cloud.fingerprints_v2(source_values,raw,KEY)
    common=admission.company_key_fingerprint(VALUES["apiKey"],KEY)
    roster_fp=admission.credential_fingerprint(roster_values,KEY)
    with live_lab.transaction() as cur:
        cur.execute("""UPDATE wokker_iiko_admission.account
            SET company_key_verified=TRUE,company_key_fingerprint=%s,roster_credential_fingerprint=%s,
                cloud_credential_fingerprint=%s,cloud_plan_fingerprint=%s,cloud_owner_verified=TRUE""",
            (common,roster_fp,fp,pfp))
    with monkeypatch.context() as m:
        m.setenv(admission._ROSTER_CREDENTIALS["apiKey"],"different-key")
        bad=FakeSession()
        with pytest.raises(ValueError):asyncio.run(_json_post(bad,_TOKEN_PATH,{**roster_values,"apiKey":"different-key"}))
        assert not bad.calls
    with monkeypatch.context() as m:
        m.setenv(admission._ROSTER_CREDENTIALS["clientSecret"],"different-secret")
        bad=FakeSession()
        with pytest.raises(ValueError):asyncio.run(_json_post(bad,_TOKEN_PATH,{**roster_values,"clientSecret":"different-secret"}))
        assert not bad.calls
    with monkeypatch.context() as m:
        m.setenv(cloud.V2_ENV["apiKey"],"different-key")
        assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))["status"]=="cloud_scope_unqualified"
        assert not fake.calls
    assert access.report_token(access.iiko_request(opener,0,VALUES))==TOKEN
    reset_budget(live_lab)
    roster=FakeSession(auth(),page())
    rt=asyncio.run(_json_post(roster,_TOKEN_PATH,roster_values))["token"]
    assert rt!=TOKEN
    reset_budget(live_lab)
    with pytest.raises(ValueError):asyncio.run(_json_post(FakeSession(),_ATTENDANCE_PATH,{},TOKEN))
    asyncio.run(_json_post(roster,_ATTENDANCE_PATH,{},rt))
    reset_budget(live_lab)
    report=asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=fake))
    assert report["provider_stop_entries"]==18 and not report["publication_allowed"]
    assert [p for p,k in fake.calls]==[cloud.AUTH_V2]+[m.value for m in cloud.source.Method]
    with live_lab.transaction() as cur:
        cur.execute("SELECT lane,count(*) FROM wokker_iiko_admission.attempt GROUP BY lane ORDER BY lane")
        assert cur.fetchall()==[("roster",2),("sales",1),("stoplists",5)]
    # An owner-approved company grant cannot be used by a strict-mode caller.
    with monkeypatch.context() as m:
        m.delenv(admission.COMPANY_MODE)
        blocked=Opener()
        with pytest.raises(access.ProbeError):access.iiko_request(blocked,0,VALUES)
        assert not blocked.paths
    # User-selected reuse of the exact attendance application is a separate
    # owner grant, uses a fresh source token (not the cached attendance token),
    # and preserves the same company lease. No extra secret env is necessary.
    from utils import iiko_stoplists_owner_preflight as owner_helper
    relation=owner_helper.credential_relations()
    assert relation=={"sales_configured":True,"roster_configured":True,"same_company_key":True,
        "same_full_credential":False,"stoplist_permission_verified":False,
        "provider_calls":0,"publication_allowed":False}
    monkeypatch.setenv(cloud.REUSE_ROSTER_ENV,"1")
    for name in cloud.V2_ENV.values():monkeypatch.delenv(name)
    reset_budget(live_lab)
    inherited=CloudSession()
    assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=inherited))["status"]=="cloud_scope_unqualified"
    assert not inherited.calls
    inherited_fp,_=cloud.fingerprints_v2(roster_values,raw,KEY)
    with live_lab.transaction() as cur:
        cur.execute("""UPDATE wokker_iiko_admission.account
            SET cloud_credential_fingerprint=%s,cloud_reuses_roster_verified=TRUE""",(inherited_fp,))
    report=asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=inherited))
    assert report["provider_stop_entries"]==18 and not report["publication_allowed"]
    assert inherited.calls[0][1]["json"]==roster_values and len(inherited.calls)==5
    with monkeypatch.context() as m:
        m.setenv(admission._ROSTER_CREDENTIALS["clientSecret"],"different")
        bad=CloudSession()
        assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=bad))["status"]=="company_key_unqualified"
        assert not bad.calls
    reset_budget(live_lab)
    limited=CloudSession((cloud.AUTH_V2,429))
    assert asyncio.run(cloud.qualification(clock=lambda:now,_session_factory=limited))["status"]=="rate_limited"
    assert len(limited.calls)==1
    blocked=Opener()
    with pytest.raises(access.ProbeError):access.iiko_request(blocked,0,VALUES)
    assert not blocked.paths
    bad=FakeSession()
    with pytest.raises(ValueError):asyncio.run(_json_post(bad,_TOKEN_PATH,roster_values))
    assert not bad.calls



def test_existing_credential_relation_no_output_or_proof(monkeypatch):
    from utils import iiko_stoplists_owner_preflight as owner
    values={"appId":"fixture-app","clientSecret":"fixture-secret","apiKey":"fixture-key"}
    for names in (admission._CREDENTIALS,admission._ROSTER_CREDENTIALS):
        for k,name in names.items():monkeypatch.setenv(name,values[k])
    report=owner.credential_relations()
    assert report["same_company_key"] is True and report["same_full_credential"] is True
    assert not report["stoplist_permission_verified"] and report["provider_calls"]==0
    assert not any(v in json.dumps(report) for v in values.values())
    monkeypatch.setenv(admission._ROSTER_CREDENTIALS["apiKey"],"different")
    report=owner.credential_relations()
    assert report["same_company_key"] is False and report["same_full_credential"] is False
    monkeypatch.delenv(admission._ROSTER_CREDENTIALS["apiKey"])
    report=owner.credential_relations()
    assert report["roster_configured"] is False and report["same_company_key"] is None
