from datetime import date
from types import SimpleNamespace
from functools import partial
import asyncio
from unittest.mock import AsyncMock

from routes import schedule_iiko_network as n


def test_native_snapshot_only_miss_never_fetches_or_writes(monkeypatch):
    plan={"today":"2026-12-22","days":[{"date":"2026-12-21","shifts":[]}]}
    point=SimpleNamespace(employees=((1,"opaque"),),date=date(2026,12,21),valid_through=date(2026,12,27))
    people={1:([],{"full_name":"Synthetic","position":"Synthetic"})}
    async def fake_run(fn,*args):
        return True if isinstance(fn, partial) else (plan,people)
    monkeypatch.setattr(n,"_run",fake_run)
    monkeypatch.setattr(n,"load_network_point",lambda *a,**kw:point)
    monkeypatch.setattr(n,"_shared_on",lambda:True)
    scope=object()
    monkeypatch.setattr(n.store,"scope_from_point",lambda *a:scope)
    seen=[]
    async def only_read(fn,*args):
        assert fn is n.store.read
        seen.append(fn)
        return None
    monkeypatch.setattr(n,"_optional",only_read)
    live=AsyncMock(side_effect=AssertionError("Unexpected iiko, ticket, or operation-budget access"))
    monkeypatch.setattr(n,"_snapshot",live)
    result=asyncio.run(n.annotate_network_week({}, "synthetic", "r", point,
                                              attendance_date=point.date,which="current",snapshot_only=True))
    assert result==plan and seen==[n.store.read]
    live.assert_not_awaited()
