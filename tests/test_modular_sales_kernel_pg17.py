"""Actual common PG17 writer + separate Sales calculation process, synthetic only."""
from datetime import datetime,timezone,timedelta,date
import math
import statistics
import time
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4,UUID

import psycopg2
import pytest
from utils.modular_iiko_kernel import Kernel as Ingest,Scope as SourceScope,Observation
from utils.modular_sales_kernel import Kernel,Scope,CLOCK

ROOT=Path(__file__).resolve().parents[1]
MARKER="WOKKER_MODULAR_SALES_PG17_FIXTURE"
SCHEMA="wokker_iiko_kernel_lab."
BASE=dict(host="127.0.0.1",port=5432,dbname="wokker_iiko_kernel_fixture",connect_timeout=3)
def connect(user,pw):return psycopg2.connect(**BASE,user=user,password=pw)
def admin():return connect("fixture_admin","synthetic_admin_only")
def writer():return connect("wokker_iiko_kernel_writer","synthetic_writer_only")
def reader():return connect("wokker_iiko_kernel_sales","synthetic_reader_only")
def query(open_conn,sql,args=()):
    conn=open_conn()
    try:
        with conn,conn.cursor() as cur:
            cur.execute(sql,args)
            return cur.fetchall() if cur.description else None
    finally:conn.close()

def row(hour,payment,amount,checks,discount,payment_checks):
    return dict(hour=hour,payment=payment,amount=amount,hour_checks=checks,
                hour_discount=discount,payment_checks=payment_checks)

MAPPING={"Cash":"Касса","Kiosk":"Киоск","Delivery":"Доставка"}

def point_rows(amount="100.00",unknown=False):
    h=datetime.now(CLOCK).hour
    data=[row(h,"Cash",amount,3,"4.00",3),row(h,"Kiosk","20.00",2,"1.00",2)]
    if unknown:
        if h>0:data.append(row(h-1,"Delivery","30.00",None,None,None))
        else:
            data=[row(0,"Cash",amount,None,None,None),row(0,"Kiosk","20.00",None,None,None),
                  row(0,"Delivery","30.00",None,None,None)]
    return data

def child():
    if os.getenv(MARKER)!="1":raise RuntimeError("fixture only")
    obj=json.load(sys.stdin)
    contexts=[Scope(UUID(s["account"]),UUID(s["revision"]),s["restaurant"],s["mapping"]) for s in obj["scopes"]]
    result=Kernel(reader,scopes=contexts,channel_mapping=MAPPING,enabled=True,fixture_only=True).read(
        obj["requested"],obj["authorized"],[date.fromisoformat(d) for d in obj["days"]])
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))

def run_process(scopes,requested,authorized,days):
    payload={"scopes":[{"account":str(s.account),"revision":str(s.revision),
        "restaurant":s.restaurant,"mapping":s.mapping} for s in scopes],
        "requested":requested,"authorized":authorized,"days":[str(d) for d in days]}
    env={"PATH":os.environ["PATH"],"PYTHONPATH":str(ROOT),"PYTHONDONTWRITEBYTECODE":"1",MARKER:"1"}
    result=subprocess.run([sys.executable,str(Path(__file__).resolve()),"child"],input=json.dumps(payload),
        text=True,capture_output=True,env=env,cwd=ROOT,timeout=10)
    assert result.returncode==0
    return json.loads(result.stdout)

@pytest.fixture
def isolated():
    if os.getenv(MARKER)!="1":pytest.skip("disposable PG17 only")
    assert query(admin,"SELECT current_database(),current_setting('server_version_num')::int/10000")==[("wokker_iiko_kernel_fixture",17)]
    query(admin,(ROOT/"tests/fixtures/modular_iiko_kernel_pg17.sql").read_text())
    a=SourceScope(uuid4(),uuid4(),"fixture_a","a"*64)
    b=SourceScope(a.account,a.revision,"fixture_b","b"*64)
    query(admin,"INSERT INTO "+SCHEMA+"account(account,revision,active) VALUES(%s,%s,true)",(str(a.account),str(a.revision)))
    for s in (a,b):
        query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES(%s,%s,%s,%s,true)",
            (str(s.account),str(s.revision),s.restaurant,s.mapping))
    return a,b

def test_independent_sales_process_version_freshness_and_no_provider_reentry(isolated):
    a,b=isolated
    scopes=[Scope(s.account,s.revision,s.restaurant,s.mapping) for s in (a,b)]
    calls=[]
    ingest=Ingest(writer,enabled=True,fixture_only=True)
    def observe(s,days,amount="100.00",unknown=False):
        calls.append(s.restaurant)
        return Observation(s,datetime.now(timezone.utc),True,{day:point_rows(amount,unknown) for day in days})
    def expire():
        query(admin,"UPDATE "+SCHEMA+"account SET not_before='-infinity'")
        query(admin,"UPDATE "+SCHEMA+"plan SET next_due='-infinity'")
    today=query(admin,"SELECT (clock_timestamp() AT TIME ZONE 'Europe/Moscow')::date")[0][0]
    days=[today-timedelta(days=1),today]
    selected=["fixture_a","fixture_b"]
    # No snapshot is not zero.
    assert run_process(scopes,selected,selected,days)["days"][0]["state"]=="incomplete"
    assert ingest.run(a,observe)=="published"
    partial=run_process(scopes,selected,selected,days)["days"]
    assert all(x["state"]=="incomplete" and x["live"] is None and x["last_good"] is None for x in partial)
    assert all(x["restaurants"][0]["live"]["turnover"]=="120.00" for x in partial)
    expire()
    assert ingest.run(b,lambda s,d:observe(s,d,"50.00",True))=="published"
    output=run_process(scopes,selected,selected,days)["days"]
    assert all(x["state"]=="fresh" and x["live"]["turnover"]=="220.00" and x["live"]["checks"] is None
               and x["live"]["discounts"] is None for x in output)
    assert all(p["checks"] is None for p in output[0]["live"]["channels"])
    assert calls==["fixture_a","fixture_b"]
    # Separate Sales process restarts/reads never cause an ingestion operation.
    assert run_process(scopes,selected,selected,days)["days"]==output
    assert calls==["fixture_a","fixture_b"]
    exact=run_process(scopes,["fixture_a"],selected,days)["days"][0]
    assert exact["live"]["checks"]==5 and exact["live"]["discounts"]=="5.00"
    assert all(x["discounts"] is None for x in exact["live"]["channels"])
    # Pin wrong scope revision/mapping, no information from matching restaurant.
    wrong=Scope(a.account,uuid4(),a.restaurant,a.mapping)
    assert run_process([wrong],["fixture_a"],["fixture_a"],days)["days"][0]["state"]=="incomplete"
    wrong=Scope(a.account,a.revision,a.restaurant,"f"*64)
    assert run_process([wrong],["fixture_a"],["fixture_a"],days)["days"][0]["state"]=="incomplete"
    # Common HOLD/refreshing never presented as live even if last-good available.
    query(admin,"UPDATE "+SCHEMA+"plan SET state='failed' WHERE restaurant='fixture_b'")
    stale=run_process(scopes,selected,selected,days)["days"][0]
    assert stale["state"]=="stale" and stale["live"] is None and stale["last_good"]["turnover"]=="220.00"
    assert stale["restaurants"][1]["freshness"]=="stale" and stale["restaurants"][1]["live"] is None
    expire()
    assert ingest.run(a,lambda s,d:observe(s,d,"130.00"))=="published"
    newer=run_process(scopes,["fixture_a"],selected,days)["days"][0]
    assert newer["live"]["turnover"]=="150.00" and newer["restaurants"][0]["generation"]==2
    # Disabled and unauthorized fail without DB connection.
    def forbidden():raise AssertionError("no DB")
    assert Kernel(forbidden,scopes=scopes,channel_mapping=MAPPING).read(selected,selected,days)=={"state":"disabled"}
    with pytest.raises(ValueError):
        Kernel(forbidden,scopes=scopes,channel_mapping=MAPPING,enabled=True,fixture_only=True).read(selected,["fixture_a"],days)
    with pytest.raises(ValueError):
        Kernel(admin,scopes=scopes,channel_mapping=MAPPING,enabled=True,fixture_only=True).read(selected,selected,days)

    # Representative 18-point warm calculation over the common snapshot
    # format. This is not a comparison against the legacy whole API.
    sources=[SourceScope(a.account,a.revision,f"perf_{i:02}","c"*64) for i in range(18)]
    points=[Scope(s.account,s.revision,s.restaurant,s.mapping) for s in sources]
    for s in sources:
        query(admin,"INSERT INTO "+SCHEMA+"plan(account,revision,restaurant,mapping,active) VALUES(%s,%s,%s,%s,true)",
            (str(s.account),str(s.revision),s.restaurant,s.mapping))
    hour=datetime.now(CLOCK).hour
    def workload(s,window):
        calls.append(s.restaurant)
        payload={}
        for d in window:
            hours=range(min(12,hour+1)) if d==today else range(12)
            payload[d]=[row(h,p,"10.00",1,"1.00",1) for h in hours for p in ("Cash","Kiosk","Delivery","App")]
        return Observation(s,datetime.now(timezone.utc),True,payload)
    for s in sources:
        expire()
        assert ingest.run(s,workload)=="published"
    assert len(calls)==21
    names=[s.restaurant for s in sources]
    kernel=Kernel(reader,scopes=points,channel_mapping={**MAPPING,"App":"Приложение"},enabled=True,fixture_only=True)
    reference=kernel.read(names,names,days)
    assert reference["days"][0]["live"]["turnover"]=="8640.00"
    expected=18*min(12,hour+1)*4
    assert reference["days"][1]["live"]["checks"]==expected
    samples=[]
    for _ in range(7):
        started=time.perf_counter()
        assert kernel.read(names,names,days)==reference
        samples.append(1000*(time.perf_counter()-started))
    assert len(calls)==21
    print("MODULAR_SALES_SNAPSHOT_BENCHMARK="+json.dumps({"points":18,"days":2,
        "rows":18*48+expected,"runs":7,"p50_ms":round(statistics.median(samples),2),
        "p95_ms":round(sorted(samples)[math.ceil(.95*len(samples))-1],2),"provider_mock_calls_during_reads":0},
        sort_keys=True),flush=True)

if __name__=="__main__":
    if sys.argv[1:]!=["child"]:raise RuntimeError("fixture only")
    child()
