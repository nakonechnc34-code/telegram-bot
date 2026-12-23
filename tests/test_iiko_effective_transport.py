"""Effective point scope and read adapter safety, no DB/provider requests."""
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID
from unittest.mock import AsyncMock
import pytest

from utils import iiko_effective_transport as transport
from utils import iiko_link_base as authority
from utils import iiko_roster_link_review as review
from utils import iiko_roster_network as network

def u(n):return str(UUID(int=n))
NOW=datetime(2026,12,22,10,tzinfo=timezone.utc)
DAY=NOW.date()
BASE=network.NetworkPoint("alpha",u(1),(u(3),),((10,u(4)),),DAY,"app","secret","key",DAY)
AUTH=authority.BaseAuthority(BASE,review.Base(DAY,DAY,(
 ("alpha",u(1),(u(3),),((10,u(4)),)),
 ("beta",u(2),(u(3),),((20,u(6)),))),"1"),frozenset({10,20}),frozenset({u(4),u(6)}))
SCOPE=transport.EffectiveScope(AUTH,replace(BASE,employees=((10,u(4)),(11,u(5)))),(10,11),"a"*64)
class DummySession:
 def __init__(self,**kw): pass
 async def __aenter__(self):return self
 async def __aexit__(self,*args):pass

def test_scope_conflicts():
 assert transport._valid(SCOPE,NOW)
 for links in (((10,u(7)),(11,u(5))),((10,u(4)),(20,u(5))),
               ((10,u(4)),(11,u(6))),((10,u(4)),(10,u(5))),
               ((10,u(4)),(11,u(4))),((10,u(4)),)):
     assert not transport._valid(replace(SCOPE,point=replace(BASE,employees=links)),NOW)
 for bad in (replace(SCOPE,allowed_ids=(10,99)),replace(SCOPE,allowed_ids=(True,)),
             replace(SCOPE,point=replace(SCOPE.point,organization_id=u(2))),
             replace(SCOPE,point=replace(SCOPE.point,attendance_types=(u(2),)))):
     assert not transport._valid(bad,NOW)

@pytest.mark.parametrize("mode,reads,success",[
 ("ok",1,True),("off",0,False),("cold",1,True),("revoked_before",0,False),
 ("stale_proof",0,False),("revoked_after",1,False),("approval_after",1,False),
 ("base_after",1,False),("bad_response",1,False),
])
def test_adapter(monkeypatch,mode,reads,success):
 monkeypatch.setattr(transport,"enabled",lambda: mode!="off")
 changes=[]
 monkeypatch.setattr(authority,"current",lambda *a:None if mode=="base_after" and changes else AUTH)
 monkeypatch.setattr(network,"_access_cache",None if mode=="cold" else
     network._Access(("app","secret","key"),"test-token",network.monotonic()+120))
 expected=object()
 n=[]
 async def resolve():
     n.append(1)
     if mode=="revoked_before" or mode=="revoked_after" and len(n)==2:return None
     if mode=="stale_proof" or mode=="approval_after" and len(n)==2:
         return replace(SCOPE,proof_revision="b"*64)
     return SCOPE
 async def read(session, point, clock, read_day, **kw):
     changes.append(1)
     assert point==SCOPE.point and read_day==DAY
     assert kw=={"reuse":True}
     if mode=="bad_response":raise ValueError
     return expected
 provider=AsyncMock(side_effect=read)
 monkeypatch.setattr(network,"_read",provider)
 actual=asyncio.run(transport.read_effective_attendance(expected=SCOPE,resolve=resolve,
                    clock=lambda:NOW,_session_factory=DummySession))
 assert provider.await_count==reads and (actual is expected)==success

@pytest.mark.parametrize("warm", [False, True])
def test_one_batch_normal_auth(monkeypatch,warm):
 access=network._Access(("app","secret","key"),"synthetic-token",network.monotonic()+120)
 monkeypatch.setattr(network,"_access_cache",access if warm else None)
 calls=[]
 async def fake_json(session,path,body,*args):
     calls.append(path)
     if path==network._TOKEN_PATH:return {"token":"synthetic-token"}
     assert path==network._ATTENDANCE_PATH and set(body["employeeIds"])=={u(4),u(5)}
     return {"items":[],"totalCount":0,"offset":0}
 monkeypatch.setattr(network,"_json_post",fake_json)
 answer=asyncio.run(network._read(object(),SCOPE.point,lambda:NOW,DAY,reuse=True))
 assert answer.rows==() and calls==([] if warm else [network._TOKEN_PATH])+[network._ATTENDANCE_PATH]
