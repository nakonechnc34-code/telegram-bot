from datetime import date, datetime, timezone
from decimal import Decimal
import importlib.util
from pathlib import Path
import pytest

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pilot_review", HERE/"deploy/sales_history_pilot_off/policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)

DAY = date(2001,1,1)
NOW = datetime(2001,1,2,1,tzinfo=timezone.utc)
OWNER = dict(user_id=99, position="Owner", is_super_admin=True, is_admin=True, login="fixture", is_fired=False)
BODY = dict(channel="all", period="custom", restaurant_key="own", date_from=DAY.isoformat(), date_to=DAY.isoformat())


def scope(**overrides):
    args = dict(central_user=OWNER, current_scope=["own", "other"], approved_principal=99,
                approved_key="own", approved_date=DAY, body=BODY, now=NOW)
    return policy.review_scope(**(args | overrides))


def test_review_single_owner_after_current_scope():
    assert scope() == "SCOPE_REVIEW_OK"


@pytest.mark.parametrize("role", ["территориальный управляющий", "HR", "руководитель проекта",
    "управляющий сменой", "специалист по стандартам", "тайный гость", "сотрудник"])
def test_other_roles_stay_denied_even_with_grant(role):
    user = OWNER | {"position":role, "is_super_admin":False, "permissions":{"sales_access":True}}
    assert scope(central_user=user) == "DENY"


@pytest.mark.parametrize("patch", [
    {"central_user":None}, {"central_user":OWNER | {"is_fired":True}},
    {"central_user":OWNER | {"position":"тайный гость"}},
    {"approved_principal":100}, {"current_scope":[]}, {"current_scope":["other"]},
    {"body":BODY | {"restaurant_key":"other"}}, {"body":BODY | {"restaurant_keys":["own","other"]}},
    {"body":BODY | {"mobile_refresh":True}}, {"body":BODY | {"channel":"hall"}},
    {"body":BODY | {"date_to":"2001-01-02"}}, {"body":BODY | {"period":"1d"}},
    {"approved_date":date(2001,1,2)}, {"now":datetime(2001,1,2)},
])
def test_bad_request_no_candidate(patch):
    assert scope(**patch) in {"DENY","HOLD"}


def test_complete_decimal_zero_requires_proof():
    expected = "a"*64
    evidence = dict(complete=True, verified=True, revision=expected, restaurant_key="own",day=DAY)
    def review(amount, evidence=evidence):
        return policy.review_snapshot(amount=amount,evidence=evidence,approved_date=DAY,
                                      approved_key="own",expected_revision=expected)
    assert review(Decimal("0")) == "SNAPSHOT_REVIEW_OK"
    assert review(Decimal("-12.50")) == "SNAPSHOT_REVIEW_OK"
    for patch in ({"complete":False},{"verified":False},{"revision":"b"*64},
                  {"restaurant_key":"other"},{"day":date(2001,1,2)}):
        assert review(Decimal("0"),evidence|patch) == "HOLD"
    for amount in (0,None,Decimal("NaN"),Decimal("Infinity")):
        assert review(amount) == "HOLD"
