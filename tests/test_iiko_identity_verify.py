"""Synthetic tests; no actual iiko request or production data."""
import asyncio
from datetime import date
from uuid import UUID
from unittest.mock import AsyncMock
import pytest
from utils import iiko_identity_verify as v
from utils import iiko_roster_network as network

def u(n): return str(UUID(int=n))
POINT=network.NetworkPoint("example",u(1),(u(3),),((10,u(4)),),date(2026,12,22),"synthetic-app","test-secret","test-key")
ROW=dict(id=u(2),mainOrganizationId=u(1),code="007",isFired=False,name="ignored")
def page(rows,**kw): return dict({"items":rows,"offset":0,"totalCount":len(rows)},**kw)

def test_exact_filters_and_minimal_output():
    assert v._body(POINT,"007")=={"filters":[{"field":"mainOrganizationId","op":"eq","value":u(1)},{"field":"code","op":"eq","value":"007"}],"offset":0,"limit":2}
    result=v._parse(page([ROW]),POINT,"007")
    assert result.status=="verified" and result.employee_id==u(2)
    assert u(2) not in repr(result) and "ignored" not in repr(result)
    assert v._parse(page([]),POINT,"007").status=="not_found"
    assert v._parse(page([ROW,ROW]),POINT,"007").status=="ambiguous"
    assert v._parse(page([ROW,ROW],totalCount=3),POINT,"007").status=="ambiguous"
    assert v._parse(page([{**ROW,"isFired":True}]),POINT,"007").status=="inactive"

@pytest.mark.parametrize("reply",[
    page([ROW],totalCount=2),page([ROW],offset=1),page([ROW],offset=False),
    page([ROW],totalCount=True),page([{**ROW,"code":"7"}]),page([{**ROW,"mainOrganizationId":u(3)}]),
    page([{**ROW,"isFired":"false"}]),page([{**ROW,"isDeleted":True}]),page([{**ROW,"id":"bad"}]),
    page([ROW,ROW,ROW]),page([{k:v for k,v in ROW.items() if k!="isFired"}]),{"items":[ROW]},
])
def test_bad_pages_never_match(reply):
    with pytest.raises(ValueError):v._parse(reply,POINT,"007")

@pytest.mark.parametrize("mode,status,reads",[
    ("ok","verified",1),("off","disabled",0),("busy","waiting",0),
    ("token","unavailable",0),("paused","waiting",0),("before","unavailable",0),
    ("after","unavailable",1),("limited","waiting",1),("error","unavailable",1),
    ("lost","unavailable",1),
])
def test_coordinator(monkeypatch,mode,status,reads):
    monkeypatch.setattr(v,"enabled",lambda: mode!="off")
    monkeypatch.setenv("WOKKER_IIKO_ROSTER_OPERATION_SCOPE",u(9))
    monkeypatch.setattr(v.account,"configured",lambda:UUID(int=8))
    monkeypatch.setattr(network,"load_network_point",lambda *a:POINT)
    monkeypatch.setattr(v,"_token",lambda p:None if mode=="token" else "test")
    checked=[]
    async def run(fn,*args):
        assert fn is v.account.check
        if mode=="paused": raise v.account.AccountPaused(60)
    gate_calls=[]
    async def gate(fn,*args):
        gate_calls.append((fn,args))
        return not ((fn is v.budget.claim_operation and mode=="busy") or (fn is v.budget.finish and mode=="lost"))
    async def recheck():
        checked.append(1)
        return not ((mode=="before" and len(checked)==2) or (mode=="after" and len(checked)==3))
    async def read(point,code,token,hold):
        assert (point,code,token,hold)==(POINT,"007","test",UUID(int=8))
        if mode=="limited":raise v.RosterLimited("120")
        if mode=="error":raise ValueError
        return v.Verification("verified",u(2))
    mocked=AsyncMock(side_effect=read)
    monkeypatch.setattr(v,"_run",run);monkeypatch.setattr(v.gates,"_optional",gate)
    monkeypatch.setattr(v,"_read",mocked)
    answer=asyncio.run(v.verify(POINT,"007",recheck=recheck))
    assert answer.status==status and mocked.await_count==reads
    assert (answer.employee_id==u(2))==(status=="verified")
    if mode=="limited":assert gate_calls[-1][1][1:3]==(False,120)
