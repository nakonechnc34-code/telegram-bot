from datetime import date,datetime,timedelta,timezone

from routes import medbooks
from utils import wokker_medbook_clock_candidate as clock


def test_source_and_clock_explicit_flags_and_exact_utc_midnight():
    enabled={"WOKKER_MEDBOOK_CLOCK_CANDIDATE":"1","WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS":"1"}
    moscow=timezone(timedelta(hours=3))
    old=date(2028,2,29)
    after_local_midnight=datetime(2028,3,1,2,59,59,tzinfo=moscow)
    at_utc_midnight=datetime(2028,3,1,3,tzinfo=moscow)
    assert clock.scan_day(at_utc_midnight,old,env={}) is None
    assert clock.scan_day(at_utc_midnight,old,env={"WOKKER_MEDBOOK_CLOCK_CANDIDATE":"1"}) is None
    assert clock.scan_day(after_local_midnight,old,env=enabled) is None
    assert clock.scan_day(at_utc_midnight,old,env=enabled)==date(2028,3,1)
    assert clock.scan_day(at_utc_midnight,date(2028,3,1),env=enabled) is None
    assert clock.scan_day(at_utc_midnight,date(2028,3,2),env=enabled) is None


def test_month_end_expiration_valid_through_leap_day_and_renewed_document():
    doctors=[{"id":1,"validity_months":1}]
    expired={"doctors":{"1":"31.01.2028"}}
    renewed={"doctors":{"1":"29.02.2028"}}
    assert medbooks.entry_status("31.01.2028",1,as_of=date(2028,2,29))=="expiring"
    assert medbooks.medbook_issue_reasons(expired,doctors,[],[],as_of=date(2028,2,29))==[]
    assert medbooks.medbook_issue_reasons(expired,doctors,[],[],as_of=date(2028,3,1))==["expired"]
    assert medbooks.medbook_issue_reasons(renewed,doctors,[],[],as_of=date(2028,3,1))==[]
    assert medbooks.medbook_issue_reasons({},doctors,[],[],as_of=date(2028,3,1))==["missing"]
    malformed={"doctors":{"1":"31.02.2028"}}
    assert medbooks.medbook_issue_reasons(malformed,doctors,[],[],as_of=date(2028,3,1))==["invalid_date"]
    optional=[{"id":2,"validity_months":1,"requirement_scope":"optional"}]
    assert medbooks.medbook_issue_reasons({},[],optional,[],as_of=date(2028,3,1))==[]
