"""Synthetic no-network tests; PG integration is separate."""
from dataclasses import replace
from datetime import date,datetime,timezone,timedelta
from unittest.mock import patch
from uuid import UUID
import pytest
from utils import iiko_roster_link_read as r
from utils.iiko_roster_link_review import Base,code_fingerprint
from utils.iiko_roster_network import NetworkPoint
U=lambda x:str(UUID(int=x))
today=date(2026,12,23)
now=datetime(2026,12,23,10,tzinfo=timezone.utc)
secret=b'x'*32
base=Base(today-timedelta(days=1),date(2027,1,1),(("a",U(1),(U(2),),((5,U(3)),)),("b",U(4),(U(8),),((6,U(9)),))),"1")
point=NetworkPoint("a",U(1),(U(2),),((5,U(3)),),today,"demo","demo","demo")
row=dict(base_digest=base.fingerprint(secret),point_key="a",organization_id=U(1),staff_id=7,remote_id=U(20),
         effective_from=today,expires_on=today,source_checked_at=now-timedelta(minutes=2),approved_at=now-timedelta(minutes=1),
         approval_id=U(21),code_digest=code_fingerprint(secret,"007"),home="a",has_name=True,active=True,not_office=True,
         not_guest=True,position="Повар",unique_code=True,code="007")

def test_additive_read():
    base_only=r.apply_rows(point,base,secret,now,[])
    result=r.apply_rows(point,base,secret,now,[row])
    assert result.point.employees==((5,U(3)),(7,U(20)))
    assert result.status=="extended" and result.revision!=base_only.revision
    assert point.employees==((5,U(3)),)

@pytest.mark.parametrize("changes",[{"home":"b"},{"active":False},{"not_office":False},{"not_guest":False},
                            {"has_name":False},{"position":"тайный гость"},{"unique_code":False},{"code":"7"}])
def test_ineligible(changes):
    assert r.apply_rows(point,base,secret,now,[dict(row,**changes)]).status=="base"

@pytest.mark.parametrize("changes",[{"staff_id":6},{"remote_id":U(9)},{"organization_id":U(4)},{"point_key":"b"},
                            {"base_digest":"0"*64},{"source_checked_at":now+timedelta(days=1)},{"code_digest":"bad"}])
def test_invalid(changes):
    with pytest.raises(r.ReviewRejected):r.apply_rows(point,base,secret,now,[dict(row,**changes)])

def test_time():
    yesterday=replace(point,date=today-timedelta(days=1))
    assert r.apply_rows(yesterday,base,secret,now,[row]).point==yesterday
    assert r.apply_rows(point,base,secret,now+timedelta(days=1),[row]).point==point

def test_off(monkeypatch):
    monkeypatch.delenv(r.READ_FLAG,raising=False)
    assert r.effective_point(None,actor_uid=1,session_key="sess",point=point,current_base=lambda:None,secret=secret).status=="off"


def test_resolve_selected_without_reauth(monkeypatch):
    from routes import portal_session
    from utils import iiko_link_base as authority, iiko_review_connection as dedicated
    from contextlib import contextmanager
    from types import SimpleNamespace
    class Cursor:
        def __init__(self):self.calls=[];self.rows=[]
        def execute(self,query,args=()):
            self.calls.append((query,args))
            if query.startswith("SHOW"):self.rows=[{"transaction_isolation":"repeatable read"}]
            elif query==r._MAIN_ELIGIBILITY:self.rows=[{k:row[k] for k in r._ELIGIBILITY_KEYS}]
        def fetchone(self):return self.rows.pop(0)
        def fetchall(self):return self.rows

    low_calls=[]
    private_rows=[{k:row[k] for k in r._EVIDENCE_KEYS}]
    class PrivateCursor:
        def execute(self,query,args):
            low_calls.append((query,args))
            assert query==r._PRIVATE_READ
        def fetchall(self):
            return list(private_rows)

    @contextmanager
    def transaction(*,read_only,serializable,primary_cur):
        assert read_only is True and serializable is False and isinstance(primary_cur,Cursor)
        yield PrivateCursor()

    monkeypatch.setattr(r,"enabled",lambda:True)
    monkeypatch.setattr(r.roster,"candidate",lambda a:True)
    monkeypatch.setattr(portal_session,"_portal_secret",lambda:secret)
    monkeypatch.setattr(authority,"current",lambda key,t:SimpleNamespace(point=point,base=base))
    monkeypatch.setattr(dedicated,"transaction",transaction)
    actor={"user_id":1,"is_super_admin":True,"is_fired":False}
    cursor=Cursor()
    result=r.resolve_selected(cursor,account=actor,actor=actor,session_key="sess",point=point,now=now)
    assert result.status=="extended"
    assert low_calls==[(r._PRIVATE_READ,(base.fingerprint(secret),"a"))]
    assert [args for q,args in cursor.calls if q==r._MAIN_ELIGIBILITY]==[([7],)]
    assert not any("wokker_review" in q and not q.startswith(("SAVEPOINT","RELEASE","ROLLBACK")) for q,_ in cursor.calls)
    for other in ({"user_id":2,"is_super_admin":True},{"user_id":1,"is_super_admin":False}):
        cursor=Cursor()
        assert r.resolve_selected(cursor,account=other,actor=actor,session_key="sess",point=point,now=now).status=="off"
        assert cursor.calls==[]
        assert len(low_calls)==1

    # Missing/malformed dedicated response is never a measured empty base.
    private_rows[:]=[{**private_rows[0],"extraneous":"not permitted"}]
    assert r.resolve_selected(Cursor(),account=actor,actor=actor,session_key="sess",point=point,now=now).status=="unavailable"
    private_rows[:]=[]
    cursor=Cursor()
    assert r.resolve_selected(cursor,account=actor,actor=actor,session_key="sess",point=point,now=now).status=="base"
    assert not any(q==r._MAIN_ELIGIBILITY for q,_ in cursor.calls)

    @contextmanager
    def unavailable(**kwargs):
        raise dedicated.DedicatedUnavailable("unavailable")
        yield
    monkeypatch.setattr(dedicated,"transaction",unavailable)
    assert r.resolve_selected(Cursor(),account=actor,actor=actor,session_key="sess",point=point,now=now).status=="unavailable"
