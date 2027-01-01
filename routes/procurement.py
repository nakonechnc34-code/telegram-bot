"""Supplier orders. Submitted orders are immutable; territory corrections are append-only."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO

from utils.wokker_notification_contract import Event, Kind, event_enabled, enqueue_async_if_enabled, restaurant_ref
import hashlib
import json
from uuid import uuid4
import secrets
import re
from zoneinfo import ZoneInfo

from aiohttp import web
import asyncpg
from openpyxl import Workbook

import db
from utils.auth_helpers import get_auth_user
from utils.sales_restaurant_status import active_sql
from utils import procurement_layout as layouts

routes = web.RouteTableDef()
NO_CACHE = {"Cache-Control": "no-store"}
MOSCOW = ZoneInfo("Europe/Moscow")
MANAGERS = frozenset({"управляющий", "управляющий рестораном", "управляющий ресторана"})
ACTIVE = active_sql("r.force_status") + (
    " AND lower(btrim(r.key)) <> 'office' AND lower(btrim(r.name)) <> 'офис'"
)
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")


class OrderError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def denied():
    return OrderError("Доступ к этому заказу не предоставлен.", 403)


def conflict(message="Сводная изменилась. Обновите её и повторите действие."):
    return OrderError(message, 409)


def today():
    return datetime.now(MOSCOW).date()


def text(value, maximum):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum or not value.isprintable():
        raise ValueError()
    return value.strip()


def integer(value, minimum=1, maximum=2**31 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError()
    return value


def order_date(value):
    day = date.fromisoformat(value)
    if value != day.isoformat() or day < date(2000, 1, 1) or day > today() + timedelta(days=366):
        raise ValueError()
    return day


def parse_catalog(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
        raise OrderError("Добавьте от 1 до 500 позиций.")
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError()
        sku = text(row["sku"], 40)
        if not SKU.fullmatch(sku) or sku.casefold() in seen:
            raise OrderError("Коды позиций должны быть уникальными: латиница, цифры, точка, дефис или подчёркивание.")
        seen.add(sku.casefold())
        result.append({"sku": sku, "name": text(row["name"], 160), "unit": text(row["unit"], 32)})
    return result


def quantities(values, catalog):
    allowed = {item["sku"]:item for item in catalog if not item.get("hidden")}
    if not isinstance(values, dict) or not values.keys() <= allowed.keys():
        raise OrderError("В заказе есть недоступные позиции.")
    result = {}
    for sku, value in values.items():
        try:
            amount, suffix = layouts.split_count(value)
        except ValueError:
            raise OrderError("Введите количество от 0 до 999999,999. Проверьте единицу.")
        if suffix and suffix not in allowed[sku].get("suffixes", []):
            raise OrderError("Для этой позиции такой формат количества не предусмотрен.")
        if amount and not suffix and not allowed[sku]["unit"]:
            raise OrderError("В бланке нет единицы для этой позиции. Укажите её перед отправкой.")
        if amount:
            result[sku] = layouts.format_count(amount,suffix)
    return result


def totals(orders):
    return layouts.subtotal(orders)


def product_price(row, column):
    cells = row.get("cells", ())
    return cells[column] if column is not None and column < len(cells) else ""


def public_catalog(catalog, blocked=frozenset(), layout=None):
    column = layouts.price_column(layout)
    return [{**{k:row[k] for k in ("sku","name","unit","article","suffixes") if k in row},
             **({"blocked":True} if row["sku"] in blocked else {}),
             **({"price":product_price(row, column)} if product_price(row, column) else {})}
            for row in catalog if not row.get("hidden")]


def enforce_item_blocks(values, blocked, catalog, previous=None):
    """Stop adding or increasing a blocked item, but never rewrite prior orders."""
    previous = previous or {}
    by_sku={row["sku"]:row["name"] for row in catalog}
    for sku in values.keys() & blocked:
        amount,suffix=layouts.split_count(values[sku])
        if sku in previous:
            before,before_suffix=layouts.split_count(previous[sku])
            if suffix==before_suffix and amount<=before:
                continue
        raise conflict(f"«{by_sku[sku]}» временно заблокирован. Уберите его или не увеличивайте прежнее количество.")


async def active_blocks(conn, supplier_id):
    rows=await conn.fetch("SELECT sku FROM procurement_item_blocks WHERE supplier_id=$1",supplier_id)
    return {row["sku"] for row in rows}


def catalog_version(catalog):
    return hashlib.sha256(json.dumps(catalog,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def iso(value):
    return value.isoformat() if value is not None else None


async def access(conn, actor_id, *, lock=False, from_portal=False):
    # Re-read live permissions inside the same transaction. No generic admin or HR access.
    user = await conn.fetchrow(
        "SELECT position, restaurant_key, additional_restaurant_keys, is_super_admin, is_fired FROM users WHERE user_id=$1"
        + (" FOR SHARE" if lock else ""), actor_id)
    if not user or user["is_fired"]:
        raise denied()
    position = " ".join((user["position"] or "").casefold().split())
    if position == "тайный гость":
        raise denied()
    # Portal role names are separate from legacy Orders titles. Recheck inside
    # the transaction even if the role changed after the portal admitted it.
    if (from_portal and not user["is_super_admin"] and position not in
            {"управляющий сменой", "территориальный управляющий"}):
        raise denied()
    territory = []
    own = []
    if user["is_super_admin"] or position == "территориальный управляющий":
        territory = await conn.fetch(f"""SELECT r.key,r.name FROM restaurants r
            WHERE {ACTIVE} AND r.territory_manager_id=$1 ORDER BY r.sort,r.name,r.key"""
            + (" FOR SHARE" if lock else ""), actor_id)
    shift_manager = position == "управляющий сменой"
    manager = shift_manager if from_portal else position in MANAGERS
    if manager and user["restaurant_key"]:
        own = await conn.fetch(f"""SELECT r.key,r.name,r.territory_manager_id FROM restaurants r
            WHERE {ACTIVE} AND r.key=$1 AND r.territory_manager_id IS NOT NULL"""
            + (" FOR SHARE" if lock else ""), user["restaurant_key"])
        # Mobile assignments grant Orders scope only to shift managers, within the
        # active primary restaurant's territory. Recheck even after admin edits.
        if shift_manager and own and user["additional_restaurant_keys"]:
            extras = await conn.fetch(f"""SELECT r.key,r.name,r.territory_manager_id FROM restaurants r
                WHERE {ACTIVE} AND r.territory_manager_id=$1 AND r.key=ANY($2::text[]) AND r.key<>$3
                ORDER BY r.sort,r.name,r.key""" + (" FOR SHARE" if lock else ""),
                own[0]["territory_manager_id"], user["additional_restaurant_keys"], user["restaurant_key"])
            own = [*own, *extras]
    return user["is_super_admin"], territory, own


async def batch(conn, territory_id, supplier, day, *, create=False, lock=False, batch_id=None):
    if create:
        await conn.execute("""INSERT INTO procurement_batches (territory_id,supplier_id,delivery_date,catalog,layout)
            VALUES ($1,$2,$3,$4::jsonb,$5::jsonb)
            ON CONFLICT (territory_id,supplier_id,delivery_date) WHERE replacement_for IS NULL DO NOTHING""",
            territory_id, supplier["id"], day, supplier["items"], supplier["layout"])
    return await conn.fetchrow("""SELECT * FROM procurement_batches
        WHERE territory_id=$1 AND supplier_id=$2 AND delivery_date=$3
          AND (CASE WHEN $4::bigint IS NULL THEN replacement_for IS NULL ELSE id=$4 END)"""
        + (" FOR UPDATE" if lock else ""), territory_id, supplier["id"], day,batch_id)


def batch_ref(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,19}",value):
        raise ValueError()
    return integer(int(value), maximum=2**63-1)



async def effective(conn, batch_id):
    rows = await conn.fetch("""SELECT o.restaurant_key,o.restaurant_name,o.submitted_at,
        o.original,o.created_by_territory,COALESCE(a.quantities,o.original) AS quantities,
        a.note,a.saved_at,o.cancelled_at FROM procurement_orders o
        LEFT JOIN LATERAL (
          SELECT quantities,note,saved_at FROM procurement_adjustments
          WHERE batch_id=o.batch_id AND restaurant_key=o.restaurant_key ORDER BY revision DESC LIMIT 1
        ) a ON TRUE
        WHERE o.batch_id=$1 ORDER BY o.restaurant_name,o.restaurant_key""", batch_id)
    return [{"key":row["restaurant_key"],"name":row["restaurant_name"],
             "submitted_at":iso(row["submitted_at"]), "original":json.loads(row["original"]),
             "quantities":{} if row["cancelled_at"] else json.loads(row["quantities"]), "note":row["note"],
             "cancelled":bool(row["cancelled_at"]),
             "adjusted_at":iso(row["saved_at"]),"created_by_territory":row["created_by_territory"]} for row in rows]


def external(orders):
    # Supplier never sees original quantities, internal notes, or who placed each order.
    return [{key: row[key] for key in ("key", "name", "quantities")} for row in orders]


def workbook(name, day, catalog, orders, layout=None, order_day=None, routing=None, *, header_contacts=False):
    if layout:
        return layouts.matrix(name,day,catalog,orders,layout,order_day,routing,header_contacts=header_contacts)
    book = Workbook()
    summary = book.active
    summary.title = "Сводная"
    detail = book.create_sheet("По ресторанам")
    summary.append(["Поставщик", name, "Дата поставки", day])
    detail.append(["Поставщик", name, "Дата поставки", day])
    summary.append(["Артикул", "Товар", "Ед.", "Всего"])
    detail.append(["Ресторан", "Артикул", "Товар", "Ед.", "Количество"])
    summed = totals(orders)
    indexed = {item["sku"]: item for item in catalog}
    for item in catalog:
        if item["sku"] in summed:
            summary.append([item.get("article",item["sku"]), item["name"], item["unit"], Decimal(summed[item["sku"]])])
    for row in orders:
        for sku, count in row["quantities"].items():
            item = indexed[sku]
            detail.append([row["name"], item.get("article",sku), item["name"], item["unit"], Decimal(count)])
    for sheet in book:
        sheet.freeze_panes = "A3"
        for col, width in zip("ABCDE", (24, 42, 28, 18, 18)):
            sheet.column_dimensions[col].width = width
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # names/catalog can never become formulas or Excel errors
    payload = BytesIO()
    book.save(payload)
    return payload.getvalue()


async def pending_supplier_snapshot(conn, record, territory_id):
    """Refresh delivery hours only before the first dispatch, within order scope."""
    snapshot = json.loads(record["final_snapshot"])
    if record["shared_at"] or record["sent_at"]:
        return snapshot
    snapshot["header_contacts"] = True
    if not snapshot.get("layout"):
        return snapshot
    issued = [row["key"] for row in snapshot["orders"] if row["quantities"]]
    if not issued:
        return snapshot
    rows = await conn.fetch(f"""SELECT r.key,p.window_text FROM restaurants r
        LEFT JOIN procurement_receiving p ON p.restaurant_key=r.key
        WHERE {ACTIVE} AND r.territory_manager_id=$1 AND r.key=ANY($2::text[])""", territory_id, issued)
    routing = snapshot.get("routing") or {}
    for row in rows:
        routing.setdefault(row["key"], {})["window"] = row["window_text"] or ""
    snapshot["routing"] = routing
    return snapshot


async def enable_supplier_routing(conn, template):
    await conn.execute("""INSERT INTO procurement_template_routing (template_id,default_supplier_id)
        SELECT $1,id FROM procurement_suppliers WHERE template_id=$1 AND archived_at IS NULL ORDER BY id LIMIT 1
        ON CONFLICT DO NOTHING""",template)


async def archive_preview(conn, sid):
    source = await conn.fetchrow(
        "SELECT template_id,archived_at FROM procurement_suppliers WHERE id=$1",sid)
    if not source:
        raise OrderError("Поставщик не найден.",404)
    if source["archived_at"]:
        return {"replacement_options":[],"affected_count":0}
    template = source["template_id"]
    options = await conn.fetch("""SELECT id,name FROM procurement_suppliers
        WHERE template_id=$1 AND id<>$2 AND archived_at IS NULL ORDER BY name,id""",template,sid)
    count = await conn.fetchval(f"""SELECT count(*)::int FROM restaurants r
        LEFT JOIN procurement_template_routing e ON e.template_id=$1
        LEFT JOIN procurement_restaurant_suppliers a ON a.restaurant_key=r.key AND a.template_id=$1
        WHERE {ACTIVE} AND r.territory_manager_id IS NOT NULL AND
            (e.template_id IS NULL OR COALESCE(a.supplier_id,e.default_supplier_id)=$2)""",
        template,sid)
    return {"replacement_options":[dict(r) for r in options],"affected_count":count}


async def configured_restaurant_counts(conn):
    # Report active restaurants that would currently see each company, independent of order dates.
    return dict(await conn.fetch(f"""WITH network AS (
            SELECT r.key FROM restaurants r WHERE {ACTIVE} AND r.territory_manager_id IS NOT NULL
        ), explicit AS (
            SELECT a.template_id,a.supplier_id,count(*)::int AS assigned
            FROM procurement_restaurant_suppliers a JOIN network n ON n.key=a.restaurant_key
            GROUP BY a.template_id,a.supplier_id
        ), mapped AS (
            SELECT template_id,sum(assigned)::int AS assigned FROM explicit GROUP BY template_id
        ), count_network AS (SELECT count(*)::int AS total FROM network)
        SELECT s.id, CASE WHEN s.archived_at IS NOT NULL THEN 0
            WHEN e.template_id IS NULL THEN n.total ELSE COALESCE(x.assigned,0) +
                CASE WHEN e.default_supplier_id=s.id THEN n.total-COALESCE(m.assigned,0) ELSE 0 END END
        FROM procurement_suppliers s CROSS JOIN count_network n
        LEFT JOIN procurement_template_routing e ON e.template_id=s.template_id
        LEFT JOIN explicit x ON x.template_id=s.template_id AND x.supplier_id=s.id
        LEFT JOIN mapped m ON m.template_id=s.template_id"""))


async def archive_supplier(conn, actor, sid, replacement):
    if sid == replacement:
        raise OrderError("Выберите другую действующую компанию.")
    source = await conn.fetchrow("SELECT template_id FROM procurement_suppliers WHERE id=$1",sid)
    if not source:
        raise OrderError("Поставщик не найден.",404)
    template = source["template_id"]
    if template is None:
        if replacement is not None:
            raise conflict("Выберите действующую компанию с тем же бланком.")
        row = await conn.fetchrow("SELECT template_id,archived_at FROM procurement_suppliers WHERE id=$1 FOR UPDATE",sid)
        if row["template_id"] is not None or row["archived_at"]:
            raise conflict("Настройки компании изменились. Обновите страницу.")
    else:
        companies = await conn.fetch("""SELECT id,archived_at FROM procurement_suppliers
            WHERE template_id=$1 ORDER BY id FOR UPDATE""",template)
        active = {r["id"] for r in companies if r["archived_at"] is None}
        if sid not in active or (replacement is not None and replacement not in active):
            raise conflict("Выберите действующую компанию с тем же бланком.")
        if replacement is None:
            # Keep the inactive target as a tombstone: no implicit fallback and old orders stay pinned.
            await conn.execute("""INSERT INTO procurement_template_routing (template_id,default_supplier_id)
                VALUES ($1,$2) ON CONFLICT DO NOTHING""",template,sid)
        else:
            await enable_supplier_routing(conn,template)
            await conn.execute("""UPDATE procurement_restaurant_suppliers
                SET supplier_id=$2,changed_by=$3,changed_at=now() WHERE supplier_id=$1 AND template_id=$4""",
                sid,replacement,actor,template)
            await conn.execute("""UPDATE procurement_template_routing SET default_supplier_id=$2
                WHERE default_supplier_id=$1 AND template_id=$3""",sid,replacement,template)
    await conn.execute("UPDATE procurement_suppliers SET archived_at=now() WHERE id=$1",sid)
    await conn.execute("""INSERT INTO admin_audit(admin_id,action,target_type,target_id,details)
        VALUES ($1,'procurement_supplier_archive','procurement_supplier',$2,$3)""",actor,str(sid),str(replacement) if replacement is not None else "without_replacement")
    return {"ok":True}


async def restore_supplier(conn, actor, sid):
    restored = await conn.fetchval("""UPDATE procurement_suppliers SET archived_at=NULL
        WHERE id=$1 AND archived_at IS NOT NULL RETURNING id""",sid)
    if restored is None:
        raise conflict("Компания уже активна или не найдена.")
    await conn.execute("""INSERT INTO admin_audit(admin_id,action,target_type,target_id,details)
        VALUES ($1,'procurement_supplier_restore','procurement_supplier',$2,'')""",actor,str(sid))
    return {"ok":True}


async def _configure(conn, actor, body):
    if body["action"] in ("preview_import", "import"):
        try:
            package=layouts.parse_package(body["package"])
        except (ValueError,TypeError,KeyError,AttributeError):
            raise OrderError("Не удалось прочитать пакет бланков. Проверьте формат и повторите.")
        if body["action"] == "import":
            templates_only = body.get("templates_only",False)
            if type(templates_only) is not bool:
                raise ValueError()
            for name, items, layout in package:
                raw_items,raw_layout=json.dumps(items),json.dumps(layout)
                tid=await conn.fetchval("""INSERT INTO procurement_templates (name,items,layout)
                    VALUES ($1,$2::jsonb,$3::jsonb)
                    ON CONFLICT(name) DO NOTHING RETURNING id""", name,raw_items,raw_layout)
                if tid and not templates_only:
                    await conn.execute("""INSERT INTO procurement_suppliers (name,items,layout,template_id)
                        VALUES ($1,$2::jsonb,$3::jsonb,$4) ON CONFLICT(name) DO NOTHING""",
                        name,raw_items,raw_layout,tid)
        return [{"name":name,"active":sum(not i["hidden"] for i in items),
                 "hidden":sum(i["hidden"] for i in items),
                 "without_unit":sum(not i["unit"] and not i["hidden"] for i in items)}
                for name,items,_ in package]
    if body["action"] == "templates":
        rows=await conn.fetch("SELECT id,name FROM procurement_templates ORDER BY name,id")
        return [dict(row) for row in rows]
    if body["action"] == "create_from_template":
        name, tid = text(body["name"],120), integer(body["template_id"])
        sid = await conn.fetchval("""INSERT INTO procurement_suppliers (name,items,layout,template_id)
            SELECT $1,items,layout,id FROM procurement_templates WHERE id=$2
            ON CONFLICT(name) DO NOTHING RETURNING id""", name, tid)
        if not sid:
            raise conflict("Бланк недоступен или такое название уже занято.")
        await enable_supplier_routing(conn,tid)
        return {"id":sid}
    if body["action"] == "create":
        name = text(body["name"], 120)
        catalog = parse_catalog(body["items"])
        sid = await conn.fetchval("""INSERT INTO procurement_suppliers (name,items)
                     VALUES ($1,$2::jsonb) ON CONFLICT (name) DO NOTHING RETURNING id""",
                     name, json.dumps(catalog))
        if not sid:
            raise conflict("Поставщик с таким названием уже есть.")
        return {"id": sid}
    sid = integer(body["supplier"])
    if body["action"] == "archive_preview":
        return await archive_preview(conn,sid)
    if body["action"] == "archive_supplier":
        replacement = body.get("replacement")
        if replacement is None and body.get("without_replacement") is not True:
            raise OrderError("Подтвердите удаление компании без замены.")
        return await archive_supplier(conn,actor,sid,integer(replacement) if replacement is not None else None)
    if body["action"] == "restore_supplier":
        return await restore_supplier(conn,actor,sid)
    supplier = await conn.fetchrow("SELECT * FROM procurement_suppliers WHERE id=$1"
        + (" FOR UPDATE" if body["action"] in ("edit_item","add_item","bind","rename","map_restaurants","set_block","grant") else ""),sid)
    if not supplier:
        raise OrderError("Поставщик не найден.", 404)
    if supplier["archived_at"] and body["action"] not in ("catalog","accounts","revoke"):
        raise conflict("Компания в архиве.")
    if body["action"] in ("catalog","edit_item","add_item","bind","rename","map_restaurants","set_block"):
        items=json.loads(supplier["items"])
        layout=json.loads(supplier["layout"]) if supplier["layout"] else None
        blocked=await active_blocks(conn,sid)
        price_col=layouts.price_column(layout)
        def revision():
            return catalog_version([items,layout,supplier["name"],supplier["template_id"],sorted(blocked)])

        def public_row(row):
            return {**{k:row[k] for k in ("sku","name","unit","article","hidden","row") if k in row},
                    "blocked":row["sku"] in blocked,
                    **({"price":product_price(row,price_col)} if price_col is not None and "cells" in row else {})}

        def saved(row):
            return {"ok":True,"sku":row["sku"],"item":public_row(row),"version":revision()}

        version=revision()
        if body["action"] == "catalog":
            directory=await conn.fetch(f"SELECT r.key,r.name FROM restaurants r WHERE {ACTIVE} ORDER BY r.name,r.key")
            return {"name":supplier["name"],"template_id":supplier["template_id"],"version":version,
                    "archived":bool(supplier["archived_at"]),
                    "excel":({"sheet":layout["sheet"],"min_row":layout["header_row"]+1,
                              "max_row":layouts.MAX_PRODUCT_ROW,"has_price":price_col is not None} if layout else None),
                    "directory":[dict(r) for r in directory],
                    "sites":[{"name":r["name"],"key":r.get("restaurant_key"),"aliases":r["aliases"]}
                             for r in layout["sites"]] if layout else [],
                    "items":[public_row(row) for row in items]}
        if body.get("version")!=version:
            raise conflict("Справочник изменился. Откройте настройки заново.")
        if body["action"] == "rename":
            name=text(body["name"],120)
            try:
                await conn.execute("UPDATE procurement_suppliers SET name=$2 WHERE id=$1",sid,name)
            except asyncpg.UniqueViolationError:
                raise conflict("Поставщик с таким названием уже есть.")
            return {"ok":True}
        if body["action"] == "map_restaurants":
            mapping=body.get("restaurants")
            if not layout or not isinstance(mapping,list) or len(mapping)!=len(layout["sites"]):
                raise ValueError()
            keys=[text(x,200) for x in mapping if x is not None]
            if len(keys)!=len(set(keys)):
                raise OrderError("Один ресторан нельзя назначить в две колонки.")
            directory=await conn.fetch(f"""SELECT r.key FROM restaurants r
                WHERE {ACTIVE} AND r.key=ANY($1::text[]) FOR SHARE""",keys)
            if set(keys)!={r["key"] for r in directory}:
                raise OrderError("В списке есть закрытый или недоступный ресторан.")
            for key,site in zip(mapping,layout["sites"]):
                site["restaurant_key"]=key
            await conn.execute("UPDATE procurement_suppliers SET layout=$2::jsonb WHERE id=$1",sid,json.dumps(layout))
            return {"ok":True}
        if body["action"] == "bind":
            tid=integer(body["template_id"])
            if supplier["template_id"] and tid!=supplier["template_id"]:
                if await conn.fetchval("""SELECT EXISTS (SELECT 1 FROM procurement_template_routing
                    WHERE template_id=$1)""",supplier["template_id"]):
                    raise conflict("Сначала переназначьте поставщиков ресторанов.")
            template=await conn.fetchrow("SELECT * FROM procurement_templates WHERE id=$1",tid)
            if not template:
                raise OrderError("Бланк не найден.",404)
            await conn.execute("""UPDATE procurement_suppliers SET template_id=$2,items=$3::jsonb,
                layout=$4::jsonb WHERE id=$1""",sid,tid,template["items"],template["layout"])
            return {"ok":True}
        if body["action"] == "add_item":
            if len(items)>=500:
                raise conflict("В каталоге уже 500 товаров.")
            name=text(body["name"],160)
            unit=text(body["unit"],32)
            article=layouts.clean(body.get("article",""),40,empty=True)
            sku="product-"+uuid4().hex
            new={"sku":sku,"name":name,"unit":unit,"article":article,"hidden":False}
            if layout:
                row=body.get("row")
                minimum=layout["header_row"]+1
                if type(row) is not int or not minimum<=row<=layouts.MAX_PRODUCT_ROW:
                    raise OrderError(f"Укажи строку Excel от {minimum} до {layouts.MAX_PRODUCT_ROW}.")
                occupied=next((i for i in items if i.get("row")==row),None)
                if occupied:
                    raise conflict(f"Строка {row} уже занята товаром «{occupied['name']}».")
                cells=[""]*len(layout["headers"])
                cells[0],cells[1],cells[layout["unit_column"]-1]=article,name,unit
                if "price" in body:
                    if price_col is None:
                        raise OrderError("В бланке нет одной однозначной колонки цены.")
                    try:
                        cells[price_col]=layouts.price_text(body["price"])
                    except ValueError:
                        raise OrderError("Укажи цену числом, не больше двух знаков после запятой.")
                new.update(row=row,cells=cells)
            elif "row" in body or "price" in body:
                raise OrderError("Для этой компании не настроен Excel-бланк.")
            items.append(new)
            if layout:
                items.sort(key=lambda i:i["row"])
            await conn.execute("UPDATE procurement_suppliers SET items=$2::jsonb WHERE id=$1",sid,json.dumps(items))
            await conn.execute("""INSERT INTO procurement_catalog_audit
                (supplier_id,sku,actor_id,old_card,new_card) VALUES ($1,$2,$3,'{}'::jsonb,$4::jsonb)""",
                sid,sku,actor,json.dumps(new))
            return saved(new)
        sku=text(body["sku"],40)
        index=next((i for i,row in enumerate(items) if row["sku"]==sku),None)
        if index is None:
            raise OrderError("Товар не найден.",404)
        old=items[index]
        if body["action"] == "set_block":
            state=body.get("blocked")
            if type(state) is not bool:
                raise ValueError()
            was=sku in blocked
            if state!=was:
                if state:
                    await conn.execute("""INSERT INTO procurement_item_blocks (supplier_id,sku,changed_by)
                        VALUES ($1,$2,$3)""",sid,sku,actor)
                else:
                    await conn.execute("DELETE FROM procurement_item_blocks WHERE supplier_id=$1 AND sku=$2",
                                       sid,sku)
                await conn.execute("""INSERT INTO procurement_catalog_audit
                    (supplier_id,sku,actor_id,old_card,new_card) VALUES ($1,$2,$3,$4::jsonb,$5::jsonb)""",
                    sid,sku,actor,json.dumps({"blocked":was}),json.dumps({"blocked":state}))
            if state:
                blocked.add(sku)
            else:
                blocked.discard(sku)
            return saved(old)

        new={**old,"name":text(body["name"],160),"unit":layouts.clean(body["unit"],32,empty=True),
             "article":layouts.clean(body["article"],40,empty=True),"hidden":body["hidden"]}
        if type(new["hidden"]) is not bool:
            raise ValueError()
        if not new["unit"] and not new.get("suffixes") and not new["hidden"]:
            raise OrderError("У открытой для заказа позиции должна быть единица.")
        if "row" in body:
            if not layout or "row" not in old:
                raise OrderError("Для этой компании не настроен Excel-бланк.")
            row=body["row"]
            minimum=layout["header_row"]+1
            if type(row) is not int or not minimum<=row<=layouts.MAX_PRODUCT_ROW:
                raise OrderError(f"Укажи строку Excel от {minimum} до {layouts.MAX_PRODUCT_ROW}.")
            occupied=next((item for item in items if item["sku"]!=sku and item.get("row")==row),None)
            if occupied:
                raise conflict(f"Строка {row} уже занята товаром «{occupied['name']}».")
            new["row"]=row
        if "cells" in old:
            unit_col=layout["unit_column"]
            new["cells"]=old["cells"].copy()
            new["cells"][0]=new["article"]
            new["cells"][1]=new["name"]
            new["cells"][unit_col-1]=new["unit"]
        if "price" in body:
            if price_col is None or "cells" not in new:
                raise OrderError("В бланке нет одной однозначной колонки цены.")
            try:
                price=layouts.price_text(body["price"])
            except ValueError:
                raise OrderError("Укажи цену числом, не больше двух знаков после запятой, или оставь пустой.")
            if price != product_price(old, price_col):
                try:
                    old_price=layouts.price_text(product_price(old, price_col))
                except ValueError:
                    old_price=None
                if price != old_price:
                    new["cells"][price_col]=price
        if new!=old:
            items[index]=new
            if layout and new.get("row")!=old.get("row"):
                items.sort(key=lambda item:item["row"])
            await conn.execute("UPDATE procurement_suppliers SET items=$2::jsonb WHERE id=$1",sid,json.dumps(items))
            await conn.execute("""INSERT INTO procurement_catalog_audit (supplier_id,sku,actor_id,old_card,new_card)
                VALUES ($1,$2,$3,$4::jsonb,$5::jsonb)""",sid,sku,actor,json.dumps(old),json.dumps(new))
        return saved(new)
    if body["action"] == "accounts":
        rows = await conn.fetch("""SELECT id,label,revoked_at FROM procurement_supplier_access
            WHERE supplier_id=$1 ORDER BY id""",sid)
        return [{"id":r["id"],"label":r["label"],"revoked":bool(r["revoked_at"])} for r in rows]
    if body["action"] == "grant":
        label = text(body["label"], 120)
        token = "order_" + secrets.token_urlsafe(32)
        created = await conn.fetchval("""INSERT INTO procurement_supplier_access (supplier_id,label,token_hash)
            VALUES ($1,$2,$3) ON CONFLICT (supplier_id,label) DO NOTHING RETURNING id""",
            sid,label,hashlib.sha256(token.encode()).hexdigest())
        if not created:
            raise conflict("Такое имя доступа уже используется. Укажите другое.")
        return {"token":token}
    if body["action"] == "revoke":
        await conn.execute("""UPDATE procurement_supplier_access SET revoked_at=now()
            WHERE supplier_id=$1 AND id=$2 AND revoked_at IS NULL""", sid, integer(body["id"]))
        return {"ok":True}
    raise ValueError()


async def supplier_operation(conn, token, action, body):
    # This bearer never reaches corporate session parsing or grants access to other systems.
    sid = await conn.fetchval("""SELECT supplier_id FROM procurement_supplier_access
         WHERE token_hash=$1 AND revoked_at IS NULL FOR SHARE""",
         hashlib.sha256(token.encode()).hexdigest())
    if not sid:
        raise OrderError("Ключ поставщика недействителен.",401)
    if action == "setup":
        name = await conn.fetchval("SELECT name FROM procurement_suppliers WHERE id=$1",sid)
        return {"suppliers":[{"id":sid,"name":name}], "supplier_access":[sid],"today":today().isoformat(),
                "restaurants":[],"territory":[],"configure":False,"can_route":False}
    if action not in ("supplier", "supplier_export") or integer(body["supplier"]) != sid:
        raise denied()
    day = order_date(body["date"])
    rows = await conn.fetch("""SELECT b.id,b.final_snapshot,b.shared_at,b.replacement_for,s.name
        FROM procurement_batches b JOIN procurement_suppliers s ON s.id=b.supplier_id
        WHERE b.supplier_id=$1 AND b.delivery_date=$2 AND b.shared_at IS NOT NULL ORDER BY b.id""", sid, day)
    if action == "supplier":
        return [{"id":str(r["id"]), "name":r["name"],"shared_at":iso(r["shared_at"]), "replacement":bool(r["replacement_for"]),
                 "orders":json.loads(r["final_snapshot"])["orders"],
                 "totals":json.loads(r["final_snapshot"])["totals"],
                 "catalog":public_catalog(json.loads(r["final_snapshot"])["catalog"])} for r in rows]
    ident = body["batch"]
    if not isinstance(ident,str) or not re.fullmatch(r"[0-9]{1,19}",ident):
        raise ValueError()
    bid = integer(int(ident), maximum=2**63-1)
    for row in rows:
        if row["id"] == bid:
            snapshot = json.loads(row["final_snapshot"])
            return workbook(row["name"], day.isoformat(), snapshot["catalog"], snapshot["orders"],
                                snapshot.get("layout"),snapshot.get("order_day"),snapshot.get("routing"),
                                header_contacts=snapshot.get("header_contacts") is True)
    raise denied()


async def assigned_suppliers(conn, template, keys, day):
    rows = await conn.fetch("""SELECT k.key,
            COALESCE(old.supplier_id,a.supplier_id,enabled.default_supplier_id) AS supplier
        FROM procurement_template_routing enabled
        CROSS JOIN unnest($2::text[]) AS k(key)
        LEFT JOIN procurement_restaurant_suppliers a ON a.template_id=enabled.template_id AND a.restaurant_key=k.key
        LEFT JOIN LATERAL (
            SELECT o.supplier_id FROM procurement_orders o
            JOIN procurement_suppliers s ON s.id=o.supplier_id
            WHERE o.restaurant_key=k.key AND s.template_id=$1 AND o.delivery_date=$3 AND o.cancelled_at IS NULL
            ORDER BY o.submitted_at,o.supplier_id LIMIT 1
        ) old ON TRUE
        WHERE enabled.template_id=$1""",template,keys,day)
    return {r["key"]:r["supplier"] for r in rows}


async def restaurant_suppliers(conn, actor, action, body, territory, *, network=False):
    if network:
        # Configuration only: do not use this scope for orders, history or territory queues.
        territory = await conn.fetch(f"""SELECT r.key,r.name FROM restaurants r WHERE {ACTIVE}
            AND r.territory_manager_id IS NOT NULL ORDER BY r.sort,r.name,r.key""")
    if not territory:
        raise denied()
    if action == "supplier_routes":
        groups = {}
        for row in await conn.fetch("""SELECT s.id,s.name,t.id AS template_id,t.name AS template,
                d.id AS default_supplier_id,e.template_id IS NOT NULL AS enabled
            FROM procurement_templates t
            LEFT JOIN procurement_template_routing e ON e.template_id=t.id
            LEFT JOIN procurement_suppliers d ON d.id=e.default_supplier_id AND d.archived_at IS NULL
            LEFT JOIN procurement_suppliers s ON s.template_id=t.id AND s.archived_at IS NULL
            WHERE e.template_id IS NOT NULL OR t.id IN (SELECT template_id FROM procurement_suppliers
                WHERE archived_at IS NULL GROUP BY template_id HAVING count(*)>1)
            ORDER BY t.name,s.id"""):
            group = groups.setdefault(row["template_id"],{"id":row["template_id"],"name":row["template"],
                "default":row["default_supplier_id"] if row["enabled"] else row["id"],"companies":[]})
            if row["id"] is not None:
                group["companies"].append({"id":row["id"],"name":row["name"]})
        keys = [r["key"] for r in territory]
        assignments = {(r["template_id"],r["restaurant_key"]):r["active_supplier"] for r in await conn.fetch(
            """SELECT a.template_id,a.restaurant_key,s.id AS active_supplier FROM procurement_restaurant_suppliers a
            LEFT JOIN procurement_suppliers s ON s.id=a.supplier_id AND s.template_id=a.template_id AND s.archived_at IS NULL
            WHERE a.restaurant_key=ANY($1::text[])""",keys)}
        for tid, group in groups.items():
            group["restaurants"] = [{**dict(r),"supplier":assignments.get((tid,r["key"]),group["default"])}
                                    for r in territory]
        return list(groups.values())
    tid = integer(body["template"])
    entries = body.get("restaurants")
    if not isinstance(entries,dict) or not 1 <= len(entries) <= len(territory):
        raise ValueError()
    changes = {text(k,200):integer(v) for k,v in entries.items()}
    keys = sorted(changes)
    owned = await conn.fetch(f"""SELECT r.key FROM restaurants r WHERE {ACTIVE}
        AND r.territory_manager_id IS NOT NULL AND ($3::boolean OR r.territory_manager_id=$1)
        AND r.key=ANY($2::text[]) ORDER BY r.key FOR UPDATE""",actor,keys,network)
    if {r["key"] for r in owned} != set(keys):
        raise denied()
    companies = await conn.fetch("""SELECT id FROM procurement_suppliers WHERE template_id=$1
        AND archived_at IS NULL ORDER BY id FOR SHARE""",tid)
    enabled = await conn.fetchval("SELECT EXISTS (SELECT 1 FROM procurement_template_routing WHERE template_id=$1)",tid)
    if (len(companies)<2 and not enabled) or not set(changes.values())<={r["id"] for r in companies}:
        raise conflict("Поставщик не использует этот бланк.")
    await enable_supplier_routing(conn,tid)
    await conn.executemany("""INSERT INTO procurement_restaurant_suppliers
        (restaurant_key,template_id,supplier_id,changed_by) VALUES ($1,$2,$3,$4)
        ON CONFLICT (restaurant_key,template_id) DO UPDATE SET
        supplier_id=EXCLUDED.supplier_id,changed_by=EXCLUDED.changed_by,changed_at=now()
        WHERE procurement_restaurant_suppliers.supplier_id<>EXCLUDED.supplier_id""",
        [(k,tid,changes[k],actor) for k in keys])
    return {"ok":True}


async def restaurant_history(conn, own, body):
    if not own:
        raise denied()
    offset = integer(body.get("offset", 0), 0, maximum=100000)
    rows = await conn.fetch("""SELECT o.batch_id,o.restaurant_key,o.restaurant_name,o.delivery_date,
            o.supplier_id,s.name AS supplier,b.finalized_at,b.shared_at,b.sent_at,
            o.original,o.created_by_territory,o.cancelled_at,COALESCE(a.quantities,o.original) AS quantities
        FROM procurement_orders o
        JOIN procurement_batches b ON b.id=o.batch_id
        JOIN procurement_suppliers s ON s.id=o.supplier_id
        LEFT JOIN LATERAL (
            SELECT quantities FROM procurement_adjustments
            WHERE batch_id=o.batch_id AND restaurant_key=o.restaurant_key
            ORDER BY revision DESC LIMIT 1
        ) a ON TRUE
        WHERE o.restaurant_key=ANY($1::text[])
        ORDER BY o.delivery_date DESC,o.supplier_id,o.restaurant_key,o.batch_id DESC
        LIMIT 26 OFFSET $2""", [r["key"] for r in own], offset)
    orders = []
    for row in rows[:25]:
        count = len(json.loads(row["quantities"]))
        status = "cancelled" if row["cancelled_at"] else ("adjusted_empty" if json.loads(row["original"]) else "not_needed") if not count else (
            "sent" if row["sent_at"] else "shared" if row["shared_at"] else
            "approved" if row["finalized_at"] else "submitted")
        orders.append({"batch":str(row["batch_id"]),"restaurant":row["restaurant_key"],"restaurant_name":row["restaurant_name"],
                       "date":iso(row["delivery_date"]),"supplier":row["supplier_id"],
                       "supplier_name":row["supplier"],"positions":count,"status":status,
                       "created_by_territory":row["created_by_territory"]})
    return {"orders":orders,"next_offset":offset+25 if len(rows)>25 else None}


async def missing_restaurants(conn, territory, supplier, template, day, answered):
    candidates = [r for r in territory if r["key"] not in answered]
    keys=[r["key"] for r in candidates]
    assigned = (await assigned_suppliers(conn,template,keys,day) if template and keys else {})
    active = {r["restaurant_key"] for r in await conn.fetch("""SELECT restaurant_key FROM procurement_orders
        WHERE supplier_id=$1 AND delivery_date=$2 AND restaurant_key=ANY($3::text[])
        AND cancelled_at IS NULL""",supplier,day,keys)} if keys else set()
    return [dict(r) for r in candidates if r["key"] not in active and assigned.get(r["key"]) in (None,supplier)]


async def template_responses(conn, template, day, keys):
    if not template or not keys:
        return set()
    rows = await conn.fetch("""SELECT DISTINCT o.restaurant_key FROM procurement_orders o
        JOIN procurement_suppliers s ON s.id=o.supplier_id
        WHERE s.template_id=$1 AND o.delivery_date=$2 AND o.restaurant_key=ANY($3::text[]) AND o.cancelled_at IS NULL""",
        template,day,keys)
    return {r["restaurant_key"] for r in rows}


async def save_territory_matrix(conn, actor, supplier, territory, record, day, body, catalog, orders, blocked):
    changes=body["changes"]
    if not isinstance(changes,dict) or not changes or len(changes)>150:
        raise ValueError()
    own={r["key"]:r for r in territory}
    if not changes.keys() <= own.keys():
        raise denied()
    if record and record["replacement_for"] and set(changes)!={record["replacement_for"]}:
        raise denied()
    if supplier["archived_at"] or day<today() or record and (record["shared_at"] or record["sent_at"]):
        raise conflict("Этот бланк доступен только для просмотра.")
    revision=record["revision"] if record else 0
    if integer(body["revision"],0)!=revision:
        raise conflict("Бланк уже изменился. Обновите его перед сохранением.")
    before={o["key"]:o for o in orders}
    pending=[]
    new_keys=[k for k in changes if k not in before]
    manual=body.get("manual_restaurants",[])
    if not isinstance(manual,list) or any(not isinstance(key,str) for key in manual):
        raise ValueError()
    manual=set(manual)
    if (manual and not supplier["template_id"]) or not manual <= set(new_keys):
        raise ValueError()
    recorded=await template_responses(conn,supplier["template_id"],day,list(manual))
    routing=(await assigned_suppliers(conn,supplier["template_id"],new_keys,day)
             if supplier["template_id"] and new_keys else {})
    for key, raw in changes.items():
        if before.get(key,{}).get("cancelled"):
            raise conflict("Отменённый заказ нельзя редактировать.")
        previous=before.get(key,{}).get("quantities",{})
        vals=quantities(raw,catalog)
        if vals==previous:
            continue
        if key in manual and key in recorded:
            raise conflict("У ресторана «"+own[key]["name"]+"» уже есть заказ или отметка по этому бланку на эту дату.")
        if key not in before and key not in manual and routing.get(key) not in (None,supplier["id"]):
            raise conflict("У ресторана «"+own[key]["name"]+"» на эту дату другой поставщик.")
        enforce_item_blocks(vals,blocked,catalog,previous)
        pending.append((key,vals))
    if not pending:
        return {"ok":True,"changed":False,"revision":revision}
    if not record:
        record=await batch(conn,actor,supplier,day,create=True,lock=True)
    for key, values in sorted(pending):
        revision+=1
        if key not in before:
            inserted=await conn.fetchval("""INSERT INTO procurement_orders
                (batch_id,supplier_id,delivery_date,restaurant_key,restaurant_name,submitted_by,original,created_by_territory)
                VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,true)
                ON CONFLICT (supplier_id,delivery_date,restaurant_key) WHERE cancelled_at IS NULL DO NOTHING RETURNING TRUE""",
                record["id"],supplier["id"],day,key,own[key]["name"],actor,json.dumps(values))
            if not inserted:
                raise conflict("Заказ ресторана на эту дату уже передан.")
        else:
            await conn.execute("""INSERT INTO procurement_adjustments
                (batch_id,restaurant_key,revision,quantities,note,actor_id)
                VALUES ($1,$2,$3,$4::jsonb,$5,$6)""",record["id"],key,revision,json.dumps(values),"Правка ТУ в общем бланке",actor)
    await conn.execute("""UPDATE procurement_batches SET revision=$2,finalized_at=NULL,final_snapshot=NULL
                          WHERE id=$1""",record["id"],revision)
    return {"ok":True,"changed":True,"revision":revision}


async def cancel_restaurant_order(conn, actor, territory, record, orders, body):
    key=text(body["restaurant"],200)
    if not any(r["key"]==key for r in territory):
        raise denied()
    order=next((o for o in orders if o["key"]==key),None)
    if not order:
        raise OrderError("У ресторана нет заказа в этом бланке.",404)
    if order["cancelled"]:
        return {"ok":True,"changed":False}
    if integer(body["revision"],0)!=record["revision"]:
        raise conflict("Бланк уже изменился. Откройте его заново перед отменой.")
    dispatched=bool(record["shared_at"] or record["sent_at"])
    if dispatched and body.get("confirm_dispatched") is not True:
        raise conflict("Бланк уже передали. Подтвердите отмену только в WOKKER.")
    await conn.execute("""UPDATE procurement_orders SET cancelled_at=now(),cancelled_by=$3
        WHERE batch_id=$1 AND restaurant_key=$2""",record["id"],key,actor)
    # Once shared or sent, the exact received version must stay reproducible.
    await conn.execute("UPDATE procurement_batches SET revision=revision+1"+
                       ("" if dispatched else ",finalized_at=NULL,final_snapshot=NULL")+" WHERE id=$1",record["id"])
    return {"ok":True,"changed":True}


async def move_delivery(conn, actor, supplier, territory, record, day, body, orders):
    new_day=order_date(body["new_date"])
    if not record or integer(body["revision"],0)!=record["revision"]:
        raise conflict("Бланк уже изменился. Обновите его перед переносом.")
    if record["replacement_for"]:
        raise conflict("Дата повторного заказа совпадает с датой отменённого заказа и не переносится.")
    if supplier["archived_at"] or day<today() or new_day<today() or record["shared_at"] or record["sent_at"]:
        raise conflict("Прошлые и переданные поставки нельзя переносить.")
    if new_day==day:
        return {"ok":True,"date":day.isoformat(),"changed":False}
    keys=[o["key"] for o in orders]
    if any(o["cancelled"] for o in orders):
        raise conflict("Бланк с отменённым заказом нельзя переносить: сохраните исходную дату отмены.")
    if not set(keys)<={r["key"] for r in territory}:
        raise conflict("Не все рестораны бланка входят в вашу действующую территорию.")
    if await batch(conn,actor,supplier,new_day):
        raise conflict("У этого поставщика уже есть бланк на выбранную дату.")
    if supplier["template_id"] and keys:
        choices=await assigned_suppliers(conn,supplier["template_id"],keys,new_day)
        if any(choices.get(k) not in (None,supplier["id"]) for k in keys):
            raise conflict("На новую дату одному из ресторанов назначен другой поставщик.")
    try:
        # Keep originals, corrections and submitted-by attribution on the same batch.
        async with conn.transaction():
            await conn.execute("""UPDATE procurement_batches SET delivery_date=$2,revision=revision+1,
                               finalized_at=NULL,final_snapshot=NULL WHERE id=$1""",record["id"],new_day)
    except asyncpg.UniqueViolationError:
        raise conflict("На выбранную дату уже существует заказ. Ничего не перенесено.")
    await conn.execute("""INSERT INTO procurement_delivery_audit
        (batch_id,old_delivery_date,new_delivery_date,actor_id) VALUES ($1,$2,$3,$4)""",record["id"],day,new_day,actor)
    return {"ok":True,"date":new_day.isoformat(),"changed":True}


async def territory_queue(conn, actor, body, territory, *, current_only=False):
    # A new read surface can require all rows in a historical batch to
    # remain in the actor's current assignment. Filter whole batches before
    # statuses, pagination or aggregates; don't change portal history.
    state = body.get("status","review")
    if state not in ("review","approved","delivered","all"):
        raise ValueError()
    offset = integer(body.get("offset",0),0,100000)
    search = body.get("search","")
    raw_day = body.get("date","")
    if not isinstance(search,str) or len(search)>100 or (search and not search.isprintable()):
        raise ValueError()
    day = order_date(raw_day) if raw_day!="" else None
    supplier_id=integer(body["supplier"]) if body.get("supplier") not in (None,"") else None
    template_id=integer(body["template"]) if body.get("template") not in (None,"") else None
    restaurant=text(body["restaurant"],200) if body.get("restaurant") not in (None,"") else None
    if restaurant and not any(r["key"]==restaurant for r in territory):
        raise denied()
    start=order_date(body["from_date"]) if body.get("from_date") else None
    end=order_date(body["to_date"]) if body.get("to_date") else None
    if start and end and start>end:
        raise OrderError("Дата «по» раньше даты «с».")
    rows = await conn.fetch("""WITH filtered AS (
        SELECT b.id,b.supplier_id,s.name AS supplier,s.template_id,COALESCE(t.name,s.name) AS template_name,
            b.delivery_date,b.replacement_for,s.archived_at,
            CASE WHEN b.sent_at IS NOT NULL THEN 'sent' WHEN b.shared_at IS NOT NULL THEN 'shared'
                 WHEN b.finalized_at IS NOT NULL THEN 'approved'
                 WHEN NOT EXISTS (SELECT 1 FROM procurement_orders o
                     WHERE o.batch_id=b.id AND o.cancelled_at IS NULL) THEN 'cancelled'
                 ELSE 'submitted' END AS status
        FROM procurement_batches b JOIN procurement_suppliers s ON s.id=b.supplier_id
        LEFT JOIN procurement_templates t ON t.id=s.template_id
        WHERE b.territory_id=$1 AND ($4='' OR strpos(lower(s.name),lower($4))>0
                                          OR strpos(lower(COALESCE(t.name,'')),lower($4))>0)
          AND ($5::date IS NULL OR b.delivery_date=$5)
          AND ($7::int IS NULL OR s.id=$7) AND ($8::int IS NULL OR s.template_id=$8)
          AND ($10::date IS NULL OR b.delivery_date >= $10) AND ($11::date IS NULL OR b.delivery_date <= $11)
          AND ($9::text IS NULL OR EXISTS (SELECT 1 FROM procurement_orders o
              WHERE o.batch_id=b.id AND o.restaurant_key=$9))
          AND EXISTS (SELECT 1 FROM procurement_orders o WHERE o.batch_id=b.id)
          AND (NOT $12::boolean OR NOT EXISTS (
              SELECT 1 FROM procurement_orders o WHERE o.batch_id=b.id
                AND (o.restaurant_key IS NULL OR o.restaurant_key<>ALL($6::text[]))))
    ), page AS (
        SELECT * FROM filtered WHERE $2='all'
            OR ($2='review' AND status='submitted')
            OR ($2='approved' AND status='approved')
            OR ($2='delivered' AND status IN ('sent','shared'))
        ORDER BY delivery_date DESC,id DESC LIMIT 26 OFFSET $3
    ), relevant AS (
        SELECT * FROM page UNION SELECT * FROM filtered WHERE status='submitted'
    ), counts AS (
        SELECT f.id,
            (SELECT count(*)::int FROM procurement_orders o WHERE o.batch_id=f.id) AS received,
            (SELECT count(*)::int FROM unnest($6::text[]) AS k(key)
              LEFT JOIN procurement_template_routing e ON e.template_id=f.template_id
              LEFT JOIN procurement_restaurant_suppliers a ON a.template_id=e.template_id AND a.restaurant_key=k.key
              LEFT JOIN LATERAL (
                SELECT o.supplier_id FROM procurement_orders o JOIN procurement_suppliers t ON t.id=o.supplier_id
                WHERE o.restaurant_key=k.key AND t.template_id=e.template_id AND o.delivery_date=f.delivery_date
                    AND o.cancelled_at IS NULL
                ORDER BY o.submitted_at,o.supplier_id LIMIT 1
              ) old ON TRUE
              WHERE f.archived_at IS NULL AND f.replacement_for IS NULL AND NOT EXISTS (SELECT 1 FROM procurement_orders o
                                WHERE o.restaurant_key=k.key AND (o.batch_id=f.id OR
                                      (o.supplier_id=f.supplier_id AND o.delivery_date=f.delivery_date AND o.cancelled_at IS NULL)))
                AND (e.template_id IS NULL OR COALESCE(old.supplier_id,a.supplier_id,e.default_supplier_id)=f.supplier_id)
            ) AS missing_count
        FROM relevant f
    ), metrics AS (
        SELECT count(*) FILTER (WHERE f.status='submitted' AND c.missing_count=0)::int AS review_ready,
               count(*) FILTER (WHERE f.status='submitted' AND c.missing_count>0)::int AS review_waiting,
               count(*) FILTER (WHERE f.status='approved')::int AS approved
        FROM filtered f LEFT JOIN counts c ON c.id=f.id
    )
    SELECT p.*,c.received,c.missing_count,m.* FROM metrics m
    LEFT JOIN page p ON TRUE LEFT JOIN counts c ON c.id=p.id
    ORDER BY p.delivery_date DESC,p.id DESC""",actor,state,offset,search.strip(),day,[r["key"] for r in territory],supplier_id,template_id,restaurant,start,end,current_only)
    metrics = {k:rows[0][k] for k in ("review_ready","review_waiting","approved")}
    orders = [{"batch":str(r["id"]),"replacement":bool(r["replacement_for"]),"supplier":r["supplier_id"],"name":r["supplier"],"date":iso(r["delivery_date"]),
               "status":r["status"],"received":r["received"],"missing_count":r["missing_count"],
               "template_name":r["template_name"],"archived":bool(r["archived_at"]),
               "expected_count":r["received"]+r["missing_count"]}
              for r in rows[:25] if r["id"] is not None]
    return {"orders":orders,"metrics":metrics,"next_offset":offset+25 if len(rows)>25 else None}


async def operation(conn, actor, action, body, *, from_portal=False):
    if action=="save_supplier_routes":
        # Lock only the actor here: restaurant rows are locked in sorted order by the write.
        # Taking share locks on all restaurants here would deadlock simultaneous writes.
        await conn.fetchval("SELECT user_id FROM users WHERE user_id=$1 FOR SHARE",actor)
    configure, territory, own = await access(
        conn, actor, lock=action in {"submit","adjust","finalize","share","mark_sent","configure","matrix_save","move_delivery","matrix_send","cancel_restaurant_order"},
        from_portal=from_portal)
    if action == "setup":
        if not (configure or territory or own):
            raise denied()
        rows = await conn.fetch("""SELECT s.id,s.name,s.template_id,t.name AS template_name,s.archived_at IS NOT NULL AS archived
            FROM procurement_suppliers s LEFT JOIN procurement_templates t ON t.id=s.template_id
            ORDER BY (s.archived_at IS NOT NULL),s.name,s.id""")
        counts = await configured_restaurant_counts(conn) if configure else {}
        return {"configure":configure,"can_route":bool(configure or territory),"territory":[dict(r) for r in territory],
                "restaurants":[{"key": r["key"],"name":r["name"]} for r in own],
                "supplier_access": [],"suppliers":[{**dict(r),**({"restaurant_count":counts[r["id"]]} if r["id"] in counts else {})} for r in rows],
                "today":today().isoformat()}
    if action == "configure":
        if not configure:
            raise denied()
        return await _configure(conn, actor, body)
    if action == "history":
        return await restaurant_history(conn, own, body)
    if action == "territory_queue":
        if not territory:
            raise denied()
        return await territory_queue(conn,actor,body,territory)
    if action in ("supplier_routes","save_supplier_routes"):
        return await restaurant_suppliers(conn, actor, action, body, territory, network=configure)
    if action == "supplier_choices":
        key, day = text(body["restaurant"],200), order_date(body["date"])
        if not any(r["key"]==key for r in own):
            raise denied()
        rows = await conn.fetch("SELECT id,name,template_id FROM procurement_suppliers WHERE archived_at IS NULL ORDER BY name,id")
        chosen = {tid:(await assigned_suppliers(conn,tid,[key],day)).get(key) for tid in {r["template_id"] for r in rows if r["template_id"]}}
        available = [r for r in rows if not r["template_id"] or chosen[r["template_id"]] in (None,r["id"])]
        ids = [r["id"] for r in available]
        detail = body.get("detail",False)
        if type(detail) is not bool:
            raise ValueError()
        if not detail:
            return ids
        locked = await conn.fetch("""SELECT s.id AS supplier,s.name FROM procurement_orders o
            JOIN procurement_suppliers s ON s.id=o.supplier_id
            WHERE o.restaurant_key=$1 AND o.delivery_date=$2 AND o.cancelled_at IS NULL ORDER BY s.name,s.id""",key,day)
        locked_ids={r["supplier"] for r in locked}
        return {"ids":list(dict.fromkeys([*ids,*(r["supplier"] for r in locked)])),
                "available":[{"id":r["id"],"name":r["name"]} for r in available if r["id"] not in locked_ids],
                "locked":[dict(r) for r in locked]}
    sid = integer(body["supplier"])
    day = order_date(body["date"])
    if action in ("supplier", "supplier_export"):
        raise denied()

    if action in ("form", "submit"):
        key = text(body["restaurant"], 200)
        restaurant = next((r for r in own if r["key"] == key), None)
        if not restaurant:
            raise denied()
        territory_id = restaurant["territory_manager_id"]
        # Never accept a client-supplied territory or another manager's restaurant.
    else:
        if not territory:
            raise denied()
        territory_id = actor

    # A stop-list write locks this same supplier row exclusively. Requests already
    # committed remain original; a blocked SKU cannot slip through a stale form.
    supplier = await conn.fetchrow("SELECT * FROM procurement_suppliers WHERE id=$1"
        + (" FOR UPDATE" if action in ("matrix_save","move_delivery") else
           " FOR SHARE" if action in ("submit","adjust","matrix_send") else ""), sid)
    if not supplier:
        raise OrderError("Поставщик не найден.", 404)
    if action in ("submit","matrix_save","move_delivery","cancel_restaurant_order"):
        # Serialize decisions about the active order and its pinned supplier.
        namespace=17462308 if supplier["template_id"] else 17462309
        await conn.execute("SELECT pg_advisory_xact_lock($1::integer,$2::integer)",namespace,supplier["template_id"] or sid)
    bid=batch_ref(body["batch"]) if "batch" in body else None
    blocked=await active_blocks(conn,sid) if action in ("form","summary","submit","adjust","matrix_save") else set()
    past=day<today()
    if action in ("form","submit"):
        if action=="submit" and bid is not None:
            raise ValueError()
        order=await conn.fetchrow("""SELECT o.original,o.created_by_territory,o.cancelled_at,b.catalog,b.layout,b.finalized_at,
            a.quantities,a.saved_at FROM procurement_orders o
            JOIN procurement_batches b ON b.id=o.batch_id
            LEFT JOIN LATERAL (SELECT quantities,saved_at FROM procurement_adjustments
              WHERE batch_id=o.batch_id AND restaurant_key=o.restaurant_key ORDER BY revision DESC LIMIT 1) a ON TRUE
            WHERE o.supplier_id=$1 AND o.delivery_date=$2 AND o.restaurant_key=$3
              AND (CASE WHEN $4::bigint IS NULL THEN o.cancelled_at IS NULL ELSE o.batch_id=$4 END)""",sid,day,key,bid)
        if bid is not None and not order:
            raise OrderError("Заказ не найден.",404)
        assigned=(await assigned_suppliers(conn,supplier["template_id"],[key],day)).get(key) if supplier["template_id"] else None
        if (supplier["archived_at"] or assigned not in (None,sid)) and not (action=="form" and order):
            raise denied()
        record=await batch(conn,territory_id,supplier,day,lock=action=="submit")
        cancelled=await conn.fetchval("""SELECT o.batch_id FROM procurement_orders o
            JOIN procurement_suppliers s ON s.id=o.supplier_id
            WHERE o.restaurant_key=$1 AND o.delivery_date=$2 AND o.cancelled_at IS NOT NULL
              AND (o.supplier_id=$3 OR s.template_id=$4)
            ORDER BY o.cancelled_at DESC,o.batch_id DESC LIMIT 1""",key,day,sid,supplier["template_id"]) if not order else None
        same_slot=cancelled and record and await conn.fetchval("""SELECT EXISTS (SELECT 1 FROM procurement_orders
            WHERE batch_id=$1 AND restaurant_key=$2)""",record["id"],key)
        final=bool(record and record["finalized_at"])
        separate=bool(cancelled and (final or same_slot))
        holder=order or (record if not separate else None) or supplier
        catalog=json.loads(holder["catalog"] if holder is not supplier else supplier["items"])
        layout=json.loads(holder["layout"]) if holder["layout"] else None
        if action=="form":
            show=catalog if order else [i for i in catalog if i["sku"] not in blocked]
            return {"catalog":public_catalog(show,blocked,layout),"version":catalog_version(catalog),
                    "locked":bool(order or final and not separate or past),
                    "submitted":bool(order),"cancelled":bool(order and order["cancelled_at"]),
                    "replacement_of":str(cancelled) if cancelled is not None else None,
                    "finalized":bool(order["finalized_at"]) if order else final and not separate,"past":past,
                    "created_by_territory":bool(order and order["created_by_territory"]),
                    "adjusted_by_territory":bool(order and order["saved_at"]),
                    "quantities":json.loads(order["quantities"] or order["original"]) if order else {}}
        if order or past or final and not separate:
            raise conflict("Заказ уже отправлен либо приём на эту дату завершён.")
        if body.get("replacement_of")!=(str(cancelled) if cancelled is not None else None):
            raise conflict("Статус заказа изменился. Откройте новый бланк заново.")
        if layout and body.get("version")!=catalog_version(catalog):
            raise conflict("Бланк успели обновить. Откройте заказ заново.")
        values=quantities(body["quantities"],catalog)
        enforce_item_blocks(values,blocked,catalog)
        if separate:
            record=await conn.fetchrow("""INSERT INTO procurement_batches
                (territory_id,supplier_id,delivery_date,catalog,layout,replacement_for)
                VALUES ($1,$2,$3,$4::jsonb,$5::jsonb,$6) RETURNING id""",
                territory_id,sid,day,supplier["items"],supplier["layout"],key)
        elif not record:
            record=await batch(conn,territory_id,supplier,day,create=True,lock=True)
        inserted=await conn.fetchval("""INSERT INTO procurement_orders
            (batch_id,supplier_id,delivery_date,restaurant_key,restaurant_name,submitted_by,original)
            VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb)
            ON CONFLICT (supplier_id,delivery_date,restaurant_key) WHERE cancelled_at IS NULL DO NOTHING RETURNING TRUE""",
            record["id"],sid,day,key,restaurant["name"],actor,json.dumps(values))
        if not inserted:
            raise conflict("Заказ на эту дату уже передан.")
        await conn.execute("UPDATE procurement_batches SET revision=revision+1 WHERE id=$1",record["id"])
        if event_enabled(Kind.ORDER_SUBMITTED):
            await enqueue_async_if_enabled(conn,Event(Kind.ORDER_SUBMITTED,
                f"order:{record['id']}:{restaurant_ref(key)}",key))
        return {"submitted":True}

    record=await batch(conn,territory_id,supplier,day,batch_id=bid,
        lock=action in {"adjust","finalize","share","mark_sent","matrix_save","move_delivery","matrix_send","cancel_restaurant_order"})
    if bid is not None and not record:
        raise OrderError("Бланк не найден.",404)
    if bid is None and action not in ("summary","export") and await conn.fetchval("""SELECT EXISTS (
        SELECT 1 FROM procurement_batches WHERE territory_id=$1 AND supplier_id=$2 AND delivery_date=$3
          AND replacement_for IS NOT NULL)""",territory_id,sid,day):
        raise conflict("На эту дату есть повторный бланк. Обновите список заказов и откройте нужный бланк.")
    catalog=json.loads(record["catalog"] if record else supplier["items"])
    raw_layout=record["layout"] if record else supplier["layout"]
    layout=json.loads(raw_layout) if raw_layout else None
    final=bool(record and record["finalized_at"])
    replacement=bool(record and record["replacement_for"])

    orders = await effective(conn, record["id"]) if record else []
    missing = []
    if action in ("summary","finalize") and not replacement and not supplier["archived_at"]:
        missing = await missing_restaurants(conn,territory,sid,supplier["template_id"],day,
                                            {o["key"] for o in orders})
    revision = record["revision"] if record else 0
    active_orders=[o for o in orders if not o["cancelled"]]
    unmapped = [order["name"] for _,order,site in layouts.placements(active_orders,layout) if not site] if layout else []
    if action == "cancel_restaurant_order":
        return await cancel_restaurant_order(conn,actor,territory,record,orders,body)
    if action == "matrix_save":
        return await save_territory_matrix(conn,actor,supplier,territory,record,day,body,catalog,orders,blocked)
    if action == "move_delivery":
        return await move_delivery(conn,actor,supplier,territory,record,day,body,orders)
    if action == "matrix_send":
        if not final or not any(row["quantities"] for row in orders):
            raise conflict("Сначала согласуйте бланк с позициями.")
        if not await conn.fetchval("""SELECT EXISTS (SELECT 1 FROM procurement_supplier_access
            WHERE supplier_id=$1 AND revoked_at IS NULL)""",sid):
            raise conflict("У поставщика нет действующего доступа. Скачайте Excel и передайте его отдельно.")
        snapshot = await pending_supplier_snapshot(conn, record, territory_id)
        await conn.execute("""UPDATE procurement_batches SET shared_at=COALESCE(shared_at,now()),
                            sent_at=COALESCE(sent_at,now()),sent_by=COALESCE(sent_by,$2),
                            final_snapshot=$3::jsonb WHERE id=$1""",record["id"],actor,json.dumps(snapshot))
        return {"ok":True}
    if action == "summary":
        editable=not (supplier["archived_at"] or past or record and (record["shared_at"] or record["sent_at"]))
        addable=[]
        if editable and not replacement and supplier["template_id"]:
            included={r["key"] for r in [*orders,*missing]}
            candidates=[dict(r) for r in territory if r["key"] not in included]
            recorded=await template_responses(conn,supplier["template_id"],day,[r["key"] for r in candidates])
            addable=[r for r in candidates if r["key"] not in recorded]
        return {"catalog":public_catalog(catalog,blocked,layout), "orders":orders, "totals":totals(orders),
                "missing":missing,"unmapped":unmapped,"revision":revision,"finalized":final,
                "shared":bool(record and record["shared_at"]), "sent":bool(record and record["sent_at"]),
                "editable":editable,"addable_restaurants":addable,"has_batch":bool(record),
                "movable":bool(record and not replacement and not any(o["cancelled"] for o in orders)),
                "replacement":replacement}
    if action == "export":
        if not final:
            raise conflict("Сначала утвердите сводную.")
        snapshot = await pending_supplier_snapshot(conn, record, territory_id)
        return workbook(supplier["name"], day.isoformat(), snapshot["catalog"], snapshot["orders"],
                        snapshot.get("layout"),snapshot.get("order_day"),snapshot.get("routing"),
                        header_contacts=snapshot.get("header_contacts") is True)
    if action == "mark_sent":
        if not final:
            raise conflict("Сначала утвердите сводную.")
        snapshot = await pending_supplier_snapshot(conn, record, territory_id)
        if not any(row["quantities"] for row in snapshot["orders"]):
            raise conflict("В сводной нет позиций для отправки.")
        await conn.execute("""UPDATE procurement_batches SET sent_at=now(),sent_by=$2,
                           final_snapshot=$3::jsonb WHERE id=$1 AND sent_at IS NULL""",
                           record["id"], actor, json.dumps(snapshot))
        return {"ok":True}
    if action == "share":
        if not final:
            raise conflict("Сначала утвердите сводную.")
        snapshot = await pending_supplier_snapshot(conn, record, territory_id)
        await conn.execute("""UPDATE procurement_batches SET shared_at=now(),
                           final_snapshot=$2::jsonb WHERE id=$1 AND shared_at IS NULL""",
                           record["id"], json.dumps(snapshot))
        return {"ok":True}
    if not record or final or integer(body["revision"], 0) != revision:
        raise conflict()
    if action == "adjust":
        key = text(body["restaurant"], 200)
        current = next((row for row in orders if row["key"]==key),None)
        if current is None:
            raise OrderError("Ресторан ещё не передал заказ.", 404)
        if current["cancelled"]:
            raise conflict("Отменённый заказ нельзя редактировать.")
        values = quantities(body["quantities"], catalog)
        enforce_item_blocks(values,blocked,catalog,current["quantities"])
        note = text(body["note"], 300)
        await conn.execute("""INSERT INTO procurement_adjustments
            (batch_id,restaurant_key,revision,quantities,note,actor_id)
            VALUES ($1,$2,$3,$4::jsonb,$5,$6)""",
            record["id"], key, revision + 1, json.dumps(values), note, actor)
        await conn.execute("UPDATE procurement_batches SET revision=revision+1 WHERE id=$1", record["id"])
    elif action == "finalize":
        if body.get("matrix") is True and (past or supplier["archived_at"]):
            raise conflict("Этот бланк доступен только для просмотра.")
        if not active_orders or body.get("matrix") is True and not any(o["quantities"] for o in active_orders):
            raise OrderError("Нет заказанных позиций.")
        if missing and body.get("allow_incomplete") is not True:
            raise conflict("Не все рестораны отправили заказ. Подтвердите неполную сводную.")
        if unmapped and body.get("allow_unmapped") is not True:
            raise conflict("Есть рестораны без колонки бланка. Подтвердите отдельные колонки.")
        routing={}
        if layout:
            issued = [r["key"] for r in orders if r["quantities"]]
            rows = await conn.fetch(f"""SELECT r.key,r.name,r.address,r.org AS legal,r.phone,
                    p.window_text AS window FROM restaurants r
                    LEFT JOIN procurement_receiving p ON p.restaurant_key=r.key
                    WHERE {ACTIVE} AND r.territory_manager_id=$1 AND r.key=ANY($2::text[])""",
                    territory_id,issued)
            routing={r["key"]:{f:r[f] or "" for f in ("name","address","legal","phone","window")} for r in rows}
        snap = {"catalog":catalog,"orders":external(active_orders),"totals":totals(active_orders),
                "layout":layout,"order_day":today().isoformat(),"routing":routing,"header_contacts":True}
        new_revision = await conn.fetchval("""UPDATE procurement_batches SET revision=revision+1,
                     final_snapshot=$2::jsonb,finalized_at=now() WHERE id=$1 RETURNING revision""", record["id"], json.dumps(snap))
        return {"ok":True, "revision":new_revision}
    else:
        raise ValueError()
    return {"ok":True}


ACTIONS = {"setup","form","submit","summary","adjust","finalize","export",
           "supplier","supplier_export","configure","share","history","mark_sent","supplier_routes","save_supplier_routes","supplier_choices","territory_queue",
           "matrix_save","move_delivery","matrix_send","cancel_restaurant_order"}


@routes.post("/api/orders/{action}")
async def handle(request, *, portal_user=None):
    action = request.match_info["action"]
    if action not in ACTIONS:
        return web.json_response({"error":"Действие не найдено."},status=404,headers=NO_CACHE)
    if portal_user is not None:
        token, is_supplier, user = "", False, portal_user
    else:
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or not auth[7:].strip():
            return web.json_response({"error":"Войдите в систему."},status=401,headers=NO_CACHE)
        token = auth[7:].strip()
        is_supplier = bool(re.fullmatch(r"order_[A-Za-z0-9_-]{43}",token))
        if not is_supplier:
            user, error = await get_auth_user(request)
            if error or not user:
                return web.json_response({"error":"Доступ запрещён."},status=403 if error=="fired" else 401,headers=NO_CACHE)
    try:
        # aiohttp's app limit is larger because other modules accept attachments.
        raw = bytearray()
        async for part in request.content.iter_chunked(16384):
            raw.extend(part)
            if len(raw) > (650000 if action=="configure" else 160000):
                raise OrderError("Слишком большой запрос.",413)
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError()
        if portal_user is not None and not is_supplier:
            from utils.closed_read_gateway_off import dispatch_if_bound
            proxied = await dispatch_if_bound(request, portal_user, body=body)
            if proxied is not None:
                return proxied
        async with db.get_pool(request.app).acquire() as conn:
            async with conn.transaction():
                if is_supplier:
                    data = await supplier_operation(conn,token,action,body)
                else:
                    data = await operation(conn,user["user_id"],action,body,from_portal=portal_user is not None)
        if isinstance(data, bytes):
            return web.Response(body=data,headers={**NO_CACHE,"Content-Disposition":"attachment; filename=wokker-order.xlsx"},
                                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        return web.json_response({"data":data},headers=NO_CACHE)
    except OrderError as exc:
        return web.json_response({"error":str(exc)},status=exc.status,headers=NO_CACHE)
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        return web.json_response({"error":"Проверьте заполнение формы."},status=400,headers=NO_CACHE)
