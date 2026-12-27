"""One explicitly selected card: same grouped report prevents a moving third response."""
import asyncio
from datetime import date, timedelta
from decimal import Decimal
import pytest
from scripts import check_iiko_sales_access as access
from utils import iiko_sales as iiko, iiko_sales_worker as worker

DAY = date(2026, 12, 23)
RMS = "3daf2d20-59e7-48f4-a27a-8bbbfb55dca1"
CARD = iiko.RestaurantCard("a", "Тест", "01")
PREVIOUS=DAY-timedelta(days=1)


def _provider(monkeypatch, scenario):
    labels = [(iiko.DAY_FIELD,"Учётный день"), (iiko.DEPARTMENT_ID,"Подразделение"),
              (iiko.NET_FIELD,"Выручка"),("Hour","Час открытия"),("Payment","Способ оплаты"),
              ("Checks","Количество чеков"),("Discounts","Сумма скидок")]
    cols=[{"name":field,"displayName":label,"canGroup":True,"canFilter":True,"canAggregate":True}
          for field,label in labels]
    methods=[(PREVIOUS,10,"Cash",20,2),(DAY,10,"Cash",100,2),(DAY,10,"Card",-10,1),(DAY,21,"Cash",30,1)]
    def group(day,hour):
        return {iiko.DAY_FIELD:day.isoformat(), iiko.DEPARTMENT_ID:RMS, "Hour":hour}
    calls=[]
    def request(opener,index,payload,token=None,**options):
        if index==0:
            return {"token":"test"}
        if index==4:
            return [{"children":[{"type":"DEPARTMENT","name":CARD.name,"code":CARD.code,"iikoUid":RMS}]}]
        assert index==3
        calls.append((payload,options["timeout"]))
        grouped="Payment" in payload["groupByRowFields"]
        agg=payload["aggregateFields"]
        if grouped and "Checks" in agg:
            if len(calls)==1:
                if scenario in {"combined_error","fallback_hourly_throttled","fallback_hourly_retry_after"}:
                    raise access.ProbeError("combined failed")
                if scenario=="throttled": raise access.ProbeHTTPError("429",status=429)
                if scenario=="retry_after": raise access.ProbeHTTPError("503",status=503,retry_after=True)
                if scenario=="empty": return {"data":[]}
            rows=[{**group(d,h),"Payment":m,iiko.NET_FIELD:amount,"Checks":count}
                  for d,h,m,amount,count in methods]
            if scenario=="missing_count" and len(calls)==1:
                rows[0].pop("Checks")
            if scenario=="missing_day" and len(calls)==1:
                rows=[row for row in rows if row[iiko.DAY_FIELD]!=PREVIOUS.isoformat()]
            if scenario=="foreign_scope" and len(calls)==1:
                rows[0][iiko.DEPARTMENT_ID]="53c9416f-a73d-481e-8e9b-0c8b2778d80d"
            if scenario=="duplicate_group" and len(calls)==1:
                rows.append(dict(rows[0]))
            if scenario=="mixed":
                rows[2]["Checks"]=2
            # A new group appears in the open hour only in the old later report.
            if scenario=="moving_third" and len(calls)==3:
                rows.append({**group(DAY,21),"Payment":"New",iiko.NET_FIELD:15,"Checks":1})
            if scenario=="combined_hourly_mismatch" and len(calls)==1:
                rows[1][iiko.NET_FIELD] += 5
            return {"data":rows}
        if grouped:
            return {"data":[{**group(d,h),"Payment":m,iiko.NET_FIELD:amount}
                            for d,h,m,amount,count in methods]}
        assert agg==[iiko.NET_FIELD,"Checks","Discounts"]
        if scenario=="hourly_error":
            raise access.ProbeError("hourly unavailable")
        if scenario in {"hourly_throttled","fallback_hourly_throttled"}:
            raise access.ProbeHTTPError("429",status=429)
        if scenario in {"hourly_retry_after","fallback_hourly_retry_after"}:
            raise access.ProbeHTTPError("503",status=503,retry_after=True)
        return {"data":[{**group(PREVIOUS,10),iiko.NET_FIELD:20,"Checks":2,"Discounts":1},
                        {**group(DAY,10),iiko.NET_FIELD:90,"Checks":3,"Discounts":4},
                        {**group(DAY,21),iiko.NET_FIELD:30,"Checks":1,"Discounts":2}]}
    monkeypatch.setattr(access,"credentials",lambda **kw:{})
    monkeypatch.setattr(access,"cached_manual_report_columns",lambda values:cols)
    monkeypatch.setattr(access,"iiko_request",request)
    monkeypatch.setattr(iiko.time,"monotonic",lambda:0)
    monkeypatch.setenv(iiko.CARD_METRICS_ENV,"true")
    monkeypatch.setenv(iiko.CARD_CHANNEL_CHECKS_ENV,"true")
    monkeypatch.delenv(iiko.COMBINED_CHECKS_CARD_ENV,raising=False)
    return calls


def counts(rows):
    return [r.get("iiko_verified_payment_checks") for r in rows]


def revenue(rows):
    return [(r["opening_hour"],r["payment_method"],r["total_amount"]) for r in rows]


def test_moving_third_report_discards_closed_hours_in_old_path_but_not_combined(monkeypatch):
    before = _provider(monkeypatch,"moving_third")
    old=iiko.fetch_card_sales(CARD,DAY,opener=object(),stop_on_throttle=True)
    assert len(before)==3
    assert counts(old[DAY])==[None,None,None] and counts(old[PREVIOUS])==[2]
    assert sum(r["iiko_hour_checks_contribution"] for r in old[DAY])==4
    after = _provider(monkeypatch,"moving_third")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    new=iiko.fetch_card_sales(CARD,DAY,opener=object(),stop_on_throttle=True)
    assert len(after)==2
    assert counts(new[DAY])==[1,2,1] and counts(new[PREVIOUS])==[2]
    # The original third NET+checks query moved to first, exact same scope,
    # grouped fields and aggregates. The independent hourly report is unchanged.
    assert before[2][0]==after[0][0] and before[1][0]==after[1][0]
    assert revenue(old[DAY])==revenue(new[DAY])
    assert sum(r["iiko_hour_checks_contribution"] for r in new[DAY])==4
    assert sum(Decimal(r["iiko_hour_discount_contribution"]) for r in new[DAY])==6


def test_mixed_payments_still_do_not_double_count(monkeypatch):
    before = _provider(monkeypatch,"mixed")
    original=iiko.fetch_card_sales(CARD,DAY,opener=object())
    assert len(before)==3
    after = _provider(monkeypatch,"mixed")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    combined=iiko.fetch_card_sales(CARD,DAY,opener=object())
    assert len(after)==2
    assert counts(original[DAY])==counts(combined[DAY])==[None,None,1]
    assert sum(r["iiko_hour_checks_contribution"] for r in combined[DAY])==4
    assert revenue(original[DAY])==revenue(combined[DAY])


@pytest.mark.parametrize("scenario",["combined_error","missing_count","empty","missing_day",
                                      "foreign_scope","duplicate_group","combined_hourly_mismatch","hourly_error"])
def test_failed_optional_report_preserves_canonical_revenue_with_at_most_three_reports(monkeypatch,scenario):
    calls=_provider(monkeypatch,scenario)
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    rows=iiko.fetch_card_sales(CARD,DAY,opener=object(),stop_on_throttle=True)[DAY]
    assert len(calls)==3
    assert [iiko.NET_FIELD] in [p["aggregateFields"] for p,_ in calls]
    assert revenue(rows)==[(10,"Card",Decimal("-10.00")),(10,"Cash",Decimal("100.00")),(21,"Cash",Decimal("30.00"))]
    assert counts(rows)==[None,None,None]
    assert not any(r.get("iiko_payment_checks_rejected") for r in rows)
    if scenario!="hourly_error":
        assert sum(r["iiko_hour_checks_contribution"] for r in rows)==4


@pytest.mark.parametrize("stop_on_throttle",[False,True])
@pytest.mark.parametrize(("scenario","expected_calls"),[
    ("throttled",1),("retry_after",1),("hourly_throttled",2),("hourly_retry_after",2),
    ("fallback_hourly_throttled",3),("fallback_hourly_retry_after",3),
])
def test_pilot_never_retries_provider_throttle(monkeypatch,scenario,expected_calls,stop_on_throttle):
    calls=_provider(monkeypatch,scenario)
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    with pytest.raises(access.ProbeHTTPError) as raised:
        iiko.fetch_card_sales(CARD,DAY,opener=object(),stop_on_throttle=stop_on_throttle)
    assert raised.value.status==429 or raised.value.retry_after
    assert len(calls)==expected_calls
    if scenario.startswith("fallback_"):
        assert calls[1][0]["aggregateFields"]==[iiko.NET_FIELD]


@pytest.mark.parametrize("scenario",["hourly_throttled","hourly_retry_after"])
def test_selected_pilot_also_stops_throttle_when_preflight_skips_combined(monkeypatch,scenario):
    calls=_provider(monkeypatch,scenario)
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    clock=iter((0,27,29,30))
    monkeypatch.setattr(iiko.time,"monotonic",lambda:next(clock,30))
    with pytest.raises(access.ProbeHTTPError):
        iiko.fetch_card_sales(CARD,DAY,opener=object())
    assert len(calls)==2 and calls[0][0]["aggregateFields"]==[iiko.NET_FIELD]


def test_hard_budget_never_starts_an_extra_fallback_if_canonical_read_cannot_fit(monkeypatch):
    calls=_provider(monkeypatch,"combined_error")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    clock=iter((0,0,41))
    monkeypatch.setattr(iiko.time,"monotonic",lambda:next(clock,41))
    with pytest.raises(iiko.SyncError):
        iiko.fetch_card_sales(CARD,DAY,opener=object(),stop_on_throttle=True)
    assert len(calls)==1


def test_insufficient_preflight_budget_keeps_original_request_order(monkeypatch):
    calls=_provider(monkeypatch,"valid")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    clock=iter((0,27,43,47))
    monkeypatch.setattr(iiko.time,"monotonic",lambda:next(clock,47))
    iiko.fetch_card_sales(CARD,DAY,opener=object())
    assert len(calls)==3
    assert calls[0][0]["aggregateFields"]==[iiko.NET_FIELD]


def test_one_exact_card_only_and_manual_history_remains_default(monkeypatch):
    calls=_provider(monkeypatch,"valid")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,"other")
    iiko.fetch_card_sales(CARD,DAY,opener=object())
    assert len(calls)==3 and calls[0][0]["aggregateFields"]==[iiko.NET_FIELD]
    calls=_provider(monkeypatch,"valid")
    iiko.fetch_card_sales(iiko.RestaurantCard("",CARD.name,CARD.code),DAY,opener=object())
    assert len(calls)==3 and calls[0][0]["aggregateFields"]==[iiko.NET_FIELD]
    calls=_provider(monkeypatch,"valid")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    iiko.fetch_card_sales_range(CARD,PREVIOUS,DAY,opener=object(),with_metrics=True,with_channel_checks=True)
    assert len(calls)==3 and calls[0][0]["aggregateFields"]==[iiko.NET_FIELD]


def test_fallback_keeps_last_verified_unchanged_snapshot(monkeypatch):
    class Conn:
        fingerprint=None
        rows=[]
        async def fetchrow(self,*args):
            if self.fingerprint is not None:
                return {"import_id":7,"fingerprint":self.fingerprint}
        async def fetchval(self,sql,*args):
            if "IS DISTINCT FROM" in sql: return False
            if "SELECT EXISTS" in sql: return bool(self.rows)
            if "INSERT INTO sales_imports" in sql: return 7
            raise AssertionError(sql)
        async def execute(self,sql,*args):
            if "INSERT INTO sales_iiko_snapshots" in sql: self.fingerprint=args[3]
            if "SET fingerprint=" in sql: self.fingerprint=args[2]
    conn=Conn()
    async def save(_conn,_import_id,_key,rows):
        conn.rows=rows
    _provider(monkeypatch,"valid")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    verified=iiko.fetch_card_sales(CARD,DAY,opener=object())[DAY]
    _provider(monkeypatch,"combined_error")
    monkeypatch.setenv(iiko.COMBINED_CHECKS_CARD_ENV,CARD.restaurant_key)
    fallback=iiko.fetch_card_sales(CARD,DAY,opener=object())[DAY]
    async def run():
        assert await worker._store_snapshot(conn,"a",DAY,verified,save)=="imported"
        assert await worker._store_snapshot(conn,"a",DAY,fallback,save)=="unchanged"
        assert [r["check_count"] for r in conn.rows]==[1,2,1]
    asyncio.run(run())
