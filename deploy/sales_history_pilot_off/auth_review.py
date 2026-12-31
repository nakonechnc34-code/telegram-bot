"""One explicitly attached synthetic test handler, never registered on WOKKER."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import json

from aiohttp import web
from routes import portal_session, portal_sales, sales
from deploy.sales_history_pilot_off.policy import review_scope, review_snapshot
from deploy.sales_history_pilot_off.export_review import Projection


@dataclass(frozen=True)
class Approval:
    principal: int
    key: str
    day: date
    revision: str


def _reply(status, data=None):
    return portal_sales.response(data if data is not None else {"status":"HOLD"}, status)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError()
        result[key] = value
    return result


def make_fixture_handler(approval, reader):
    """Expected to be attached only by a synthetic TestServer.

    Approval and reader are in-process trusted test inputs, not request data.
    Central auth retains its original session-store contract (TTL writes).
    Sales reader sees key/day/revision only and has no access to auth pool.
    """
    async def authorize(request, body):
        user = await portal_session.get_portal_session_user(request)
        if user is None:
            return 401
        if not (portal_sales.sales_allowed(user) and user.get("is_super_admin") is True
                and user.get("user_id") == approval.principal):
            return 403  # including territorial managers, even with mobile network read
        scope = await sales._sales_restaurant_scope(request, user=user, active_only=True, portal_read=True)
        # psycopg2 RealDictRow is a server-owned mapping subclass. Normalize
        # only this authenticated object, never request JSON or IPC claims.
        return 200 if review_scope(central_user=dict(user), current_scope=scope,
            approved_principal=approval.principal, approved_key=approval.key,
            approved_date=approval.day, now=datetime.now(timezone.utc), body=body) == "SCOPE_REVIEW_OK" else 403

    async def handler(request):
        # Same exact central Host/Origin rules, with additional duplicate header
        # and legacy identity rejection for this closed fixture review.
        if (request.method != "POST" or request.headers.getall("Host",[]) != [portal_session.PORTAL_HOST]
                or not portal_session.is_portal_same_origin(request)
                or request.headers.getall("Authorization", []) or request.headers.getall("X-Token", [])
                or request.headers.getall("X-Wokker-Portal", []) or request.query_string):
            return _reply(401)
        if request.headers.getall("Cookie", []) == [] or len(request.headers.getall("Cookie", [])) != 1:
            return _reply(401)
        raw_cookie = request.headers.get("Cookie", "")
        if sum(part.strip().split("=",1)[0] == portal_session.PORTAL_COOKIE_NAME
               for part in raw_cookie.split(";")) != 1:
            return _reply(401)
        if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 1024:
            return _reply(400)
        try:
            body = json.loads(await request.read(), object_pairs_hook=_unique_pairs)
        except (ValueError,TypeError,UnicodeDecodeError,RecursionError):
            return _reply(400)
        if type(body) is not dict:
            return _reply(400)
        try:
            status = await authorize(request, body)
            if status != 200:
                return _reply(status)
            projection = await reader(approval.key, approval.day, approval.revision)
            if type(projection) is not Projection or projection.complete is not True:
                return _reply(503)
            evidence = dict(complete=True, verified=True, revision=projection.revision,
                            restaurant_key=projection.restaurant_key,day=projection.day)
            if review_snapshot(amount=projection.turnover, evidence=evidence,
                approved_date=approval.day, approved_key=approval.key,
                expected_revision=approval.revision) != "SNAPSHOT_REVIEW_OK":
                return _reply(503)
            # Recheck the real central session + access after awaiting reader,
            # preventing fixture revocation/demotion while it computed.
            status = await authorize(request, body)
            if status != 200:
                return _reply(status)
            return _reply(200, {"historical_fixture":True, "day":approval.day.isoformat(),
                                "restaurant_key":approval.key,"turnover":str(projection.turnover)})
        except Exception:
            return _reply(503)
    return handler
