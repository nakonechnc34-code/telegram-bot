"""Offline review of a future single-day reader. Not a route or an auth provider."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from decimal import Decimal
import re
import sys

MSK = ZoneInfo("Europe/Moscow")


def review_scope(*, central_user, current_scope, approved_principal, approved_key,
                 approved_date, body, now):
    """Call only after real central authentication and fresh server-side scope.

    Synthetic review only. Inputs 'approved_*' must be independently operator
    bound in future; they are not browser parameters or authentication tokens.
    This function cannot make a database call, enable pilot or issue a grant.
    """
    from routes.portal_sales import sales_allowed
    from routes.portal_session import _staff_account
    from utils.sales_directory import is_sales_office

    if (type(central_user) is not dict or not _staff_account(central_user)
            or not sales_allowed(central_user)
            or central_user.get("is_super_admin") is not True
            or type(approved_principal) is not int or approved_principal <= 0
            or type(central_user.get("user_id")) is not int
            or central_user["user_id"] != approved_principal):
        return "DENY"
    # First review is explicitly limited to one named owner. TU (mobile vs
    # desktop), HR/RP, standards and every other role stay HOLD.
    if (type(approved_key) is not str or not approved_key or len(approved_key) > 150
            or not approved_key.isprintable() or approved_key != approved_key.strip()
            or is_sales_office("", approved_key)
            or type(current_scope) not in (list, tuple, set, frozenset)
            or approved_key not in current_scope):
        return "DENY"
    if (type(approved_date) is not date or type(now) is not datetime or now.tzinfo is None
            or now.utcoffset() is None or approved_date >= now.astimezone(MSK).date()):
        return "HOLD"
    want = {"channel": "all", "period": "custom", "restaurant_key": approved_key,
            "date_from": approved_date.isoformat(), "date_to": approved_date.isoformat()}
    if type(body) is not dict or body != want:
        return "DENY"
    return "SCOPE_REVIEW_OK"


def review_snapshot(*, amount, evidence, approved_date, approved_key, expected_revision):
    """Check a bounded fixture row. Never present incomplete or stale as zero.

    Completeness and revision must have been proven by a separate verifier;
    this shape check cannot prove the evidence's truth.
    """
    if type(evidence) is not dict or set(evidence) != {
        "complete", "verified", "revision", "restaurant_key", "day"
    }:
        return "HOLD"
    if (evidence["complete"] is not True or evidence["verified"] is not True
            or type(expected_revision) is not str or not re.fullmatch("[a-f0-9]{64}", expected_revision)
            or evidence["revision"] != expected_revision or evidence["restaurant_key"] != approved_key
            or evidence["day"] != approved_date
            or type(amount) is not Decimal or not amount.is_finite()):
        return "HOLD"
    return "SNAPSHOT_REVIEW_OK"


if __name__ == "__main__":
    if not sys.argv[1:]:
        print("OFF")
    elif sys.argv[1:] == ["--review"]:
        print("OFF; AUTH_POOL_REQUIRED; ACL_REQUIRED; DATA_PARITY_REQUIRED; REAL_PILOT_HOLD")
    else:
        print("HOLD")
        sys.exit(78)
