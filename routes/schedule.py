"""Authenticated scheduling endpoints; only scheduling storage is mutable."""
import json
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo
from aiohttp import web
from db import _run
from routes.portal_session import is_mobile_portal_session
from utils.auth_helpers import get_auth_user
from utils.schedule_access import schedule_allowed
from utils import schedule_repository as store, schedule_workspace as workspace, schedule_settings as settings

routes = web.RouteTableDef()


def _default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError("Unsupported schedule response value")


def respond(data, status=200):
    return web.json_response(data, status=status,
                             dumps=lambda value: json.dumps(value, ensure_ascii=False, default=_default),
                             headers={"Cache-Control":"no-store"})


async def _dispatch(request, action):
    # Unlike legacy endpoints, never accept a session token in URL or JSON.
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer ") or not auth[7:].strip():
        return respond({"error":"Требуется авторизация"},401)
    user, err = await get_auth_user(request)
    if err or not user:
        return respond({"error":"Доступ запрещён"},403 if err in (403,"fired") else 401)
    if action == "save" or action.startswith("settings_"):
        from routes.portal_launch import _entry_active
        if _entry_active():
            return respond({"error": "Откройте расписание через Wokker Users на компьютере."}, 403)
    return await handle_schedule(request, action, user)


def _mobile_client(request):
    if is_mobile_portal_session(request):
        return True
    headers = request.headers
    ua = headers.get("User-Agent", "").lower()
    return (
        headers.get("Sec-CH-UA-Mobile") == "?1"
        or headers.get("Sec-CH-UA-Platform", "").strip('"').lower() in {"android", "ios"}
        or any(device in ua for device in ("android", "iphone", "ipad", "ipod"))
    )


from utils.schedule_access import publication_start


async def handle_schedule(request, action, user):
    """Shared authorization and dispatch for portal cookies and legacy bearer sessions."""
    permission = "schedule.write" if action in {"save", "publish"} else (
        "schedule.configure" if action.startswith("settings_") else "schedule.open"
    )
    if not schedule_allowed(user, permission):
        return respond({"error": "Доступ запрещён"}, 403)
    mobile = _mobile_client(request)
    if mobile and permission != "schedule.open":
        return respond({"error": "Расписание настраивается только на компьютере."}, 403)
    try:
        if request.content_length is not None and request.content_length > 262144:
            return respond({"error":"Слишком большой запрос"},413)
        body = await request.json()
        if not isinstance(body,dict):
            raise store.ScheduleInvalid("Некорректный запрос")
        if action.startswith("settings_"):
            key = body.get("restaurant_key")
            if key is not None and (not isinstance(key,str) or not key or len(key)>200):
                raise store.ScheduleInvalid("Некорректный ресторан")
            actor = user["user_id"]
            if action == "settings_read":
                result = await _run(settings.read,actor,key)
            elif action == "settings_company":
                result = await _run(settings.save_company,actor,body["revision"],body["roles"])
            else:
                if key is None:
                    raise store.ScheduleInvalid("Выберите ресторан")
                result = await _run(settings.save_restaurant,actor,key,body["revision"],body["fot_percent"],body.get("hours"))
            return respond({"success":True,"data":result})
        field = "date" if action in {"save", "publish"} else "monday"
        raw = body[field]
        if not isinstance(raw,str) or len(raw)!=10:
            raise store.ScheduleInvalid("Некорректная дата")
        day = date.fromisoformat(raw)
        if day.isoformat()!=raw:
            raise store.ScheduleInvalid("Некорректная дата")
        actor = user["user_id"]
        if action=="overview":
            result = await _run(workspace.overview,actor,day)
            result["can_configure"] = not mobile and schedule_allowed(user, "schedule.configure")
        elif action=="restaurants":
            result = await _run(workspace.restaurants,actor,day)
        else:
            key = body["restaurant_key"]
            if not isinstance(key,str) or not key or len(key)>200:
                raise store.ScheduleInvalid("Некорректный ресторан")
            if action=="week":
                navigation = body.get("navigation",False)
                if type(navigation) is not bool or (mobile and navigation):
                    raise store.ScheduleInvalid("Некорректный запрос")
                if navigation:
                    result = await _run(workspace.week,actor,key,day,not mobile,True)
                    result["navigation"]["can_configure"] = schedule_allowed(user, "schedule.configure")
                else:
                    result = await _run(workspace.week,actor,key,day,not mobile)
                start = publication_start()
                if start is not None and not mobile and schedule_allowed(user, "schedule.write"):
                    result["publication_start"] = max(start, datetime.now(ZoneInfo("Europe/Moscow")).date())
            elif action == "publish":
                start = publication_start()
                if start is None or day < start:
                    return respond({"error":"Публикация недоступна на эту дату."},404)
                result = await _run(store.publish_day,actor,key,day,body["revision"])
            else:
                result = await _run(store.save_day,actor,key,day,body["revision"],body["shifts"],
                                    body.get("visible_before"))
        if mobile and action in {"overview", "week"}:
            result["can_edit"] = False
        return respond({"success":True,"data":result})
    except store.ScheduleForbidden:
        return respond({"error":"Доступ запрещён"},403)
    except store.ScheduleConflict as exc:
        return respond({"error":str(exc)},409)
    except store.ScheduleInvalid as exc:
        return respond({"error":str(exc)},400)
    except (KeyError,ValueError,TypeError):
        return respond({"error":"Некорректный запрос"},400)


@routes.post("/api/schedule/restaurants")
async def restaurants(request):
    return await _dispatch(request,"restaurants")


@routes.post("/api/schedule/week")
async def week(request):
    return await _dispatch(request,"week")


@routes.post("/api/schedule/day/save")
async def save_day(request):
    return await _dispatch(request,"save")


@routes.post("/api/schedule/settings")
async def read_settings(request):
    return await _dispatch(request,"settings_read")


@routes.post("/api/schedule/settings/company/save")
async def save_company_settings(request):
    return await _dispatch(request,"settings_company")


@routes.post("/api/schedule/settings/restaurant/save")
async def save_restaurant_settings(request):
    return await _dispatch(request,"settings_restaurant")


@routes.post("/api/schedule/overview")
async def overview(request):
    return await _dispatch(request,"overview")
