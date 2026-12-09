"""Isolated API for reviewing and editing portal access presets.

Do not enable on the working portal before module-specific API gates have
adopted the resolved decision. An editor is not itself an authorization grant.
"""
from aiohttp import web
from psycopg2.extras import Json, RealDictCursor

from db import _run, get_conn
from routes.portal_session import get_portal_session_user, is_portal_same_origin
from utils.portal_policy import ACTIONS, GUEST, Role, Scope, SCOPE_RANK, action_scope, resolve


routes = web.RouteTableDef()
NAMES = {
    "управляющий": Role.MANAGER, "управляющий рестораном": Role.MANAGER,
    "управляющий ресторана": Role.MANAGER,
    "территориальный управляющий": Role.TERRITORY,
    "hr": Role.HR, "hr-специалист": Role.HR, "hr специалист": Role.HR,
    "руководитель проекта": Role.PROJECT, "тайный гость": Role.GUEST,
    "сотрудник": Role.EMPLOYEE,
}


def role_for(position, is_super_admin=False):
    if is_super_admin:
        return Role.OWNER
    text=" ".join((position or "").casefold().split()).replace("‑","-").replace("–","-")
    return NAMES.get(text,Role.OTHER)


def clean_grants(raw, role):
    if not isinstance(raw,dict) or len(raw)>len(ACTIONS):
        raise ValueError("Некорректная матрица прав.")
    result={}
    for key,value in raw.items():
        if key not in ACTIONS or key in GUEST or ACTIONS[key].owner_only:
            raise ValueError("Это право нельзя назначить через матрицу.")
        if value is None:
            continue
        try:
            scope=Scope(value)
        except (ValueError,TypeError):
            raise ValueError("Некорректная область доступа.") from None
        if scope not in SCOPE_RANK or (scope!=Scope.NONE and resolve(role,key,{key:scope})!=scope):
            raise ValueError("Область доступа шире разрешённой для этой должности.")
        result[key]=scope.value
    return result


class Conflict(Exception):
    pass


def edit_record(actor_id, kind, ident, replacement=None, revision=None):
    if kind not in {"position","person"}:
        raise ValueError("Выбери должность или сотрудника.")
    with get_conn() as conn, conn.cursor(cursor_factory=RealDictCursor) as c:
        c.execute("SELECT is_super_admin,is_fired FROM users WHERE user_id=%s FOR SHARE",(actor_id,))
        actor=c.fetchone()
        if not actor or actor["is_super_admin"] is not True or actor["is_fired"]:
            raise PermissionError()
        if kind=="position":
            c.execute("SELECT name AS position,is_archived AS blocked,FALSE AS super FROM positions WHERE id=%s FOR UPDATE",(ident,))
            read="SELECT permissions,revision FROM portal_position_grants WHERE position_id=%s"
            write="""INSERT INTO portal_position_grants(position_id,permissions,revision) VALUES (%s,%s,%s)
                     ON CONFLICT(position_id) DO UPDATE SET permissions=excluded.permissions,
                       revision=excluded.revision,updated_at=now()"""
        else:
            c.execute("SELECT position,is_fired AS blocked,is_super_admin AS super FROM users WHERE user_id=%s FOR UPDATE",(ident,))
            read="SELECT permissions,revision FROM portal_person_grants WHERE user_id=%s"
            write="""INSERT INTO portal_person_grants(user_id,permissions,revision) VALUES (%s,%s,%s)
                     ON CONFLICT(user_id) DO UPDATE SET permissions=excluded.permissions,
                       revision=excluded.revision,updated_at=now()"""
        target=c.fetchone()
        if target is None or target["blocked"] or target["super"]:
            raise PermissionError()
        role=role_for(target["position"])
        if role==Role.GUEST:
            raise PermissionError()
        c.execute(read,(ident,))
        existing=c.fetchone()
        granted=existing["permissions"] if existing else {}
        version=existing["revision"] if existing else 0
        inherited={}
        if kind=="person":
            c.execute("""SELECT pg.permissions FROM positions p JOIN portal_position_grants pg ON pg.position_id=p.id
                        WHERE NOT p.is_archived AND lower(btrim(p.name))=lower(btrim(%s))
                        ORDER BY p.id LIMIT 2""",(target["position"],))
            matched=c.fetchall()
            if len(matched)==1:
                inherited=matched[0]["permissions"]
        if replacement is not None:
            if type(revision) is not int or revision!=version:
                raise Conflict()
            proposed=clean_grants(replacement,role)
            if proposed!=granted:
                version+=1
                c.execute(write,(ident,Json(proposed),version))
                c.execute("""INSERT INTO portal_grants_history
                   (subject_kind,subject_id,changed_by,revision,before_grants,after_grants)
                   VALUES (%s,%s,%s,%s,%s,%s)""",(kind,ident,actor_id,version,Json(granted),Json(proposed)))
                granted=proposed
        effective={key:action_scope(role,key,granted if kind=="position" else inherited,
                               granted if kind=="person" else None).value for key in ACTIONS}
        return {"role":role.value,"permissions":granted,"inherited":inherited,"effective":effective,"revision":version}


def response(data,status=200):
    return web.json_response(data,status=status,headers={"Cache-Control":"no-store"})


@routes.get("/api/portal/access/catalog")
async def catalog(request):
    user=await get_portal_session_user(request)
    if not user or user.get("is_super_admin") is not True:
        return response({"error":"Доступ запрещён."},403)
    return response({"actions":{k:{"label":v.title,"module":v.domain,"owner_only":v.owner_only}
                                for k,v in ACTIONS.items() if k not in GUEST}})


@routes.post("/api/portal/access/{operation:read|save}")
async def access(request):
    if not is_portal_same_origin(request):
        return response({"error":"Доступ запрещён."},403)
    user=await get_portal_session_user(request)
    if not user or user.get("is_super_admin") is not True:
        return response({"error":"Доступ запрещён."},403)
    try:
        # Presets are tiny. A bounded body also avoids parsers running on uploads.
        if request.content_type!="application/json" or request.content_length is None or request.content_length>16384:
            raise ValueError("Некорректный запрос.")
        body=await request.json()
        if not isinstance(body,dict) or type(body.get("id")) is not int or not 1<=body["id"]<=2**63-1:
            raise ValueError("Выбери должность или сотрудника.")
        save=request.match_info["operation"]=="save"
        if save and not isinstance(body.get("permissions"),dict):
            raise ValueError("Некорректная матрица прав.")
        result=await _run(edit_record,user["user_id"],body.get("kind"),body["id"],
                          body["permissions"] if save else None,body.get("revision"))
        return response({"data":result})
    except ValueError as exc:
        return response({"error":"Проверь должность, сотрудника и выбранную область доступа."},400)
    except Conflict:
        return response({"error":"Права уже изменились. Обнови карточку перед сохранением."},409)
    except PermissionError:
        return response({"error":"Редактирование этих прав недоступно."},403)
