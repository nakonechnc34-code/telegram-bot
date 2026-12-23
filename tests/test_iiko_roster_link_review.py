"""Synthetic tests for storage contract; no real records or production calls."""
from datetime import datetime, date, timezone
from dataclasses import replace
from uuid import UUID
from unittest.mock import patch
import pytest
from utils import iiko_roster_link_review as r

U=lambda n:str(UUID(int=n))
secret=b'x'*32
today=date(2026,12,23)
now=datetime(2026,12,23,10,tzinfo=timezone.utc)
base=r.Base(today,date(2027,1,1),(("a",U(1),(U(2),),((5,U(3)),)),("b",U(4),(U(8),),((6,U(9)),))),"1")
ev=r.Evidence(U(10),1,r.session_fingerprint(secret,"sess"),base.fingerprint(secret),"a",U(1),7,U(20),r.code_fingerprint(secret,"007"),now,today,today)
class Cursor:
    def __init__(self):
        self.out=[]; self.inserted=False
        self.card=dict(user_id=7,code="007",position="Повар",restaurant_key="a",has_name=True,is_fired=False,office_employee=False)
    def execute(self,sql,args=()):
        if sql.startswith("SHOW"):self.out=[{"transaction_isolation":"serializable"}]
        elif "btrim(personnel_number) AS code" in sql:self.out=[self.card]
        elif "SELECT user_id FROM users WHERE btrim" in sql:self.out=[{"user_id":7}]
        elif "SELECT approval_id" in sql:self.out=[]
        elif "SELECT count" in sql:self.out=[{"n":0}]
        elif "INSERT INTO" in sql:self.inserted=True;self.out=[{"approval_id":U(10)}]
        else: raise AssertionError(sql)
    def fetchone(self):return self.out.pop(0)
    def fetchall(self):return self.out

@pytest.mark.parametrize("mode",["ok","disabled","foreign_org","foreign_remote","foreign_staff","stale_base","other_session","expired","future_date","changed_code","changed_home","revoked"])
def test_storage(monkeypatch,mode):
    cur=Cursor(); proof=ev
    monkeypatch.setenv(r.FLAG,"0" if mode=="disabled" else "1")
    updates={"foreign_org":{"organization":U(4)},"foreign_remote":{"remote_id":U(9)},"foreign_staff":{"staff_id":6},
             "stale_base":{"base_digest":"0"*64},"other_session":{"session_digest":r.session_fingerprint(secret,"other")},
             "expired":{"source_checked_at":now.replace(hour=8)},"future_date":{"effective_from":date(2026,12,24)}}
    proof=replace(proof,**updates.get(mode,{}))
    if mode=="changed_code":cur.card["code"]="07"
    if mode=="changed_home":cur.card["restaurant_key"]="b"
    with patch.object(r.roster,"_actor",return_value={"user_id":1}),patch.object(r.roster,"_private_actor",return_value=mode!="revoked"),patch.object(r.roster,"_read_restaurant",return_value={"key":"a"}):
        call=lambda:r.approve_addition(cur,actor_uid=1,session_key="sess",evidence=proof,current_base=lambda:base,secret=secret,now=now)
        if mode=="ok":assert call()=="approved" and cur.inserted
        else:
            with pytest.raises(r.ReviewRejected):call()
            assert not cur.inserted

def test_full_base_fingerprint():
    assert base.fingerprint(secret)!=replace(base,generation="2").fingerprint(secret)
    assert base.fingerprint(secret)==replace(base,points=tuple(reversed(base.points))).fingerprint(secret)
    with pytest.raises(r.ReviewRejected):
        replace(base,points=(base.points[0],("b",U(4),(U(8),),((5,U(9)),)))).fingerprint(secret)
