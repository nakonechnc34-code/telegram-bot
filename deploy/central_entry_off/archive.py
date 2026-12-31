"""Opt-in ARCHIVE FILE proof route, isolated fixture or expiring operator binding.

No login, cookie minting, production registration, source export or iiko gate.
A separately attested private projection and current central registry are
mandatory for the explicitly armed private operator; never ordinary production registration.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import re

from aiohttp import web
from routes import portal_session as central, portal_sales, sales
from deploy.central_entry_off import gate
from deploy.sales_history_pilot_off.policy import review_scope

PATH = "/api/portal/closed/sales-archive"
PROOF = "HISTORICAL_FILE_GROUP_MATCH_ONLY"


@dataclass(frozen=True)
class ArchiveApproval:
    principal: int
    key: str
    day: date
    revision: str
    expected_amount: Decimal


@dataclass(frozen=True)
class ArchiveRow:
    key: str
    day: date
    revision: str
    amount: Decimal
    proof: str


def mount_fixture(app, approval=None, read=None):
    """No route by default. Synthetic test adapter; not an actual-data installer."""
    if approval is None and read is None:
        return
    return _mount(app, approval, read, None)


def mount_armed(app, approval, read, expires_at):
    """Explicit private operator entry only; never mounted in the main app."""
    now=datetime.now(timezone.utc)
    if (type(expires_at) is not datetime or expires_at.tzinfo is None
            or not now<expires_at<=now+timedelta(minutes=30)):
        raise ValueError("unapproved pilot window")
    return _mount(app, approval, read, expires_at)


def _mount(app, approval, read, deadline):
    if (type(approval) is not ArchiveApproval or not callable(read)
            or type(approval.principal) is not int or approval.principal <= 0
            or type(approval.key) is not str or not approval.key
            or type(approval.day) is not date or type(approval.revision) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", approval.revision)
            or type(approval.expected_amount) is not Decimal
            or not approval.expected_amount.is_finite()):
        raise ValueError("invalid private binding")
    day = approval.day.isoformat()
    fixed = dict(channel="all", period="custom", restaurant_key=approval.key,
                 date_from=day, date_to=day)

    async def authorize(request):
        if deadline is not None and datetime.now(timezone.utc)>=deadline:
            return 403
        user = await central.get_portal_session_user(request)
        if user is None:
            return 401
        if (user.get("is_super_admin") is not True or user["user_id"] != approval.principal
                or not portal_sales.sales_allowed(user)):
            return 403
        scope = await sales._sales_restaurant_scope(request, user=user, active_only=True, portal_read=True)
        allowed = review_scope(central_user=dict(user), current_scope=scope, approved_principal=approval.principal,
                               approved_key=approval.key, approved_date=approval.day, body=fixed,
                               now=datetime.now(timezone.utc))
        return 0 if allowed == "SCOPE_REVIEW_OK" else 403

    async def check(request):
        denial = gate.boundary(request)
        if denial:
            return web.Response(status=denial, headers=gate.HEADERS)
        if request.content_type != "application/json" or request.content_length != 2 or await request.read() != b"{}":
            return web.Response(status=400, headers=gate.HEADERS)
        try:
            denial = await authorize(request)
            if denial:
                return web.Response(status=denial, headers=gate.HEADERS)
            row = await read(approval.key, approval.day, approval.revision)
            # Never elevate archive file parity into a provider-certified snapshot.
            if (type(row) is not ArchiveRow or row.key != approval.key or row.day != approval.day
                    or row.revision != approval.revision or row.proof != PROOF
                    or type(row.amount) is not Decimal or not row.amount.is_finite()
                    or row.amount != approval.expected_amount):
                return web.Response(status=503, headers=gate.HEADERS)
            denial = await authorize(request)
            if denial:
                return web.Response(status=denial, headers=gate.HEADERS)
            return web.json_response({"proof": PROOF, "historical_only": True, "iiko_certified": False,
                                      "day": day, "restaurant_key": approval.key,
                                      "turnover": str(row.amount)}, headers=gate.HEADERS)
        except Exception:
            return web.Response(status=503, headers=gate.HEADERS)

    app.router.add_post(PATH, check)
