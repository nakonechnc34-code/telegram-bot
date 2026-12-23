"""One-page comparison checks on fabricated employees only."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from routes import roster_source_probe as probe
from utils import iiko_roster_network as net


def uid(n):
    return str(UUID(int=n))


DAY = date(2026,12,22)
NOW = datetime(2026,12,22,20,45,tzinfo=timezone.utc)
POINT = net.NetworkPoint("alpha",uid(1),(uid(2),),tuple((i,uid(i)) for i in (3,4,5)),
                         DAY,"synthetic-app","test-secret","test-key")


def row(person, kind, event):
    return dict(id=uid(event),organizationId=uid(1),attendanceTypeId=uid(kind),employeeId=uid(person),
                startAt="2026-12-22T08:22:00+03:00",endAt="2026-12-22T23:00:00+03:00",isClosed=True)


def page(items):
    return dict(items=items,offset=0,totalCount=len(items))


def test_distinct_people_not_events():
    items = [row(3,2,10),row(3,6,11),row(4,6,12)]
    items[2].update(isClosed=False,endAt=None)
    assert probe._counts(POINT,page(items),NOW)==dict(with_allowed=1,other_only=1,no_row=1)
    assert probe._counts(POINT,page([]),NOW)==dict(with_allowed=0,other_only=0,no_row=3)


@pytest.mark.parametrize("bad",[
    dict(offset=True),dict(totalCount=True),dict(totalCount=2),dict(items=None),
    page([row(3,2,10)]*2),page([row(9,2,10)]),page([dict(row(3,2,10),organizationId=uid(12))]),
    page([dict(row(3,2,10),isDeleted=True)]),page([dict(row(3,2,10),isClosed=False)]),
    page([dict(row(3,2,10),startAt="2026-12-21T08:00:00+03:00")]),
    page([row(3,2,10+i) for i in range(51)]),
])
def test_bad_page_no_partial_measurement(bad):
    with pytest.raises(ValueError):
        probe._counts(POINT,{**page([row(3,2,10)]),**bad},NOW)


def test_one_attendance_post_without_type_closed_payment_or_pagination(monkeypatch):
    sender=AsyncMock(return_value=page([]))
    monkeypatch.setattr(probe,"_json_post",sender)
    monkeypatch.setattr(probe.roster,"_service_now",lambda: NOW+timedelta(days=1))
    counts,at=asyncio.run(probe._read(POINT,"fixture"))
    assert counts["no_row"]==3 and sender.await_count==1 and at.date()>POINT.date
    _,path,body,token=sender.await_args.args
    assert path=="/api/employees/v1/attendance/list" and token=="fixture"
    assert body==dict(organizationId=uid(1),employeeIds=[uid(3),uid(4),uid(5)],limit=50,offset=0,
                      startAt="2026-12-22T00:00:00+03:00",endAt="2026-12-22T23:59:59+03:00")


def test_token_requires_exact_credentials_and_margin(monkeypatch):
    monkeypatch.setattr(net,"monotonic",lambda:10)
    for credentials,expires,result in [
        (("other","test-secret","test-key"),100,None),
        (("synthetic-app","test-secret","test-key"),22,None),
        (("synthetic-app","test-secret","test-key"),23,"cached")]:
        monkeypatch.setattr(net,"_access_cache",net._Access(credentials,"cached",expires))
        assert probe._token(POINT)==result


@pytest.mark.parametrize("mode,expected,reads",[
    ("ok","measured",1),("no_token","unavailable",0),("busy","waiting",0),
    ("paused","waiting",0),("limited","waiting",1),("lost_lease","unavailable",1),
    ("before","unavailable",0),("after","unavailable",1),("error","unavailable",1),
    ("revoked","forbidden",1),
])
def test_orchestration(monkeypatch,mode,expected,reads):
    point_set=(POINT,UUID(int=1),UUID(int=2),DAY)
    stages=[]; budget_calls=[]
    async def run(fn,*args):
        if fn is probe._scope:
            stages.append("scope")
            if mode=="revoked" and len(stages)==3: raise PermissionError
            changed=(mode=="before" and len(stages)==2) or (mode=="after" and len(stages)==3)
            return (*point_set[:3], DAY-timedelta(days=1)) if changed else point_set
        assert fn is probe.account_hold.check and args==(UUID(int=2),)
        if mode=="paused": raise probe.account_hold.AccountPaused(60)
    async def gate(fn,*args):
        budget_calls.append((fn,args))
        return not ((fn is probe.budget.claim_operation and mode=="busy") or
                    (fn is probe.budget.finish and mode=="lost_lease"))
    async def read(point,token):
        if mode=="limited": raise probe.RosterLimited(None)
        if mode=="error": raise ValueError
        return dict(with_allowed=1,other_only=0,no_row=2),NOW
    reader=AsyncMock(side_effect=read)
    monkeypatch.setattr(probe,"_run",run);monkeypatch.setattr(probe.gates,"_optional",gate)
    monkeypatch.setattr(probe,"_read",reader)
    monkeypatch.setattr(probe,"_token",lambda pt:None if mode=="no_token" else "cached")
    code,body=asyncio.run(probe.compare({},"sess","alpha",DAY))
    assert body.get("status",body.get("error"))==expected and reader.await_count==reads
    assert code==(403 if mode=="revoked" else 200)
    if expected=="measured":
        assert set(body)=={"status","work_date","observed_msk","with_allowed","other_only","no_row"}
        assert body["observed_msk"]=="2026-12-22T23:45:00+03:00"
    else: assert "no_row" not in body
    if mode=="limited": assert budget_calls[-1][1][1:3]==(False,60)
