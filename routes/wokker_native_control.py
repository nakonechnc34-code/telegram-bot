"""Native read-only adapter for the existing redacted, completed CONTROL reports."""
import db
from routes.portal_control import _response, registry, report, standards_reports_allowed, territory_mobile_reports_allowed
from routes.portal_control_mobile import allowed
from routes.portal_pilot import primary_enabled
from utils.portal_policy import Scope


def control_access(request, account):
    return primary_enabled(request) and (
        allowed(account) or territory_mobile_reports_allowed(account) or standards_reports_allowed(account))


async def serve_control(request, account):
    if request.content_type != "application/json" or not 0 < (request.content_length or 0) <= 8192:
        return _response({"error": "Некорректный запрос."}, 400)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError()
        if request.match_info["operation"] == "registry":
            if set(body) - {"offset"}:
                raise ValueError()
            reader = registry
            body = {**body, "mode": "completed"}
        else:
            reader = report
        async with db.get_pool(request.app).acquire() as conn:
            return await reader(conn, account, Scope.NETWORK, body)
    except (ValueError, TypeError, RecursionError):
        return _response({"error": "Проверь данные запроса."}, 400)
