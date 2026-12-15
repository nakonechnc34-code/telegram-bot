"""Procurement contract and PostgreSQL workflow with synthetic restaurants."""
import asyncio
from io import BytesIO
import os

import asyncpg
from aiohttp.test_utils import TestClient, TestServer
from openpyxl import load_workbook
import pytest

from routes import procurement as p


def test_catalog_is_unique_and_quantities_are_decimal():
    catalog = p.parse_catalog([{"sku":"rice","name":"Рис","unit":"кг"}])
    assert p.quantities({"rice":"1,200"}, catalog) == {"rice":"1.200"}
    assert p.quantities({"rice":"0"},catalog) == {}
    assert p.totals([{"quantities":{"rice":"0.1"}},{"quantities":{"rice":"0.2"}}]) == {"rice":"0.3"}
    for raw in ("nan","-1","1.0001","2e3",1):
        with pytest.raises(p.OrderError):
            p.quantities({"rice":raw},catalog)
    with pytest.raises(p.OrderError):
        p.parse_catalog(catalog + [{**catalog[0],"sku":"RiCe"}])
    with pytest.raises(p.OrderError):
        p.quantities({"other":"5"},catalog)


def test_xlsx_keeps_numeric_amounts_but_formula_like_names_are_literal():
    rows = [{"name":"=2+2","quantities":{"rice":"2.50"}},{"name":"Б","quantities":{"rice":"4"}}]
    catalog = [{"sku":"rice","name":"=2+3","unit":"кг"}]
    book = load_workbook(BytesIO(p.workbook("=1+1","2026-12-10",catalog,rows)))
    assert book["Сводная"]["B1"].data_type == "s"
    assert book["Сводная"]["B3"].data_type == "s"
    assert book["Сводная"]["D3"].value == 6.5
    assert book["По ресторанам"]["A3"].data_type == "s"
    assert book["По ресторанам"]["E3"].value == 2.5


@pytest.mark.skipif(not os.environ.get("PROCUREMENT_TEST_DSN"), reason="isolated PostgreSQL required")
def test_real_http_postgres_workflow():
    from pathlib import Path
    from uuid import uuid4
    from aiohttp import web
    from unittest.mock import patch
    from routes import wokker_native as native

    async def scenario():
        dsn = os.environ["PROCUREMENT_TEST_DSN"]
        schema = "procurement_" + uuid4().hex
        admin = await asyncpg.connect(dsn)
        await admin.execute(f"CREATE SCHEMA {schema}")
        try:
            async with asyncpg.create_pool(dsn,min_size=1,max_size=5,server_settings={"search_path":schema}) as pool:
                root = Path(__file__).resolve().parents[1]
                for _ in range(2):
                    for name in ("000_create_core_tables.sql","052_admin_office_employee.sql","054_supplier_orders.sql","055_procurement_item_blocks.sql","057_procurement_dispatch.sql","058_mobile_staff_assignment.sql","059_procurement_admin_workspace.sql","060_procurement_territory_matrix.sql", "061_procurement_order_cancellation.sql", "062_procurement_replacement_orders.sql"):
                        await pool.execute((root/"database"/name).read_text())
                await pool.execute("""INSERT INTO users (user_id,full_name,position,restaurant_key,is_super_admin)
                    VALUES (1,'ТУ 1','Территориальный управляющий','a',true),
                    (2,'ТУ 2','Территориальный управляющий','d',false),
                    (3,'УС А','Управляющий рестораном','a',false),
                    (4,'УС Б','Управляющий','b',false),
                    (5,'УС Д','Управляющий ресторана','d',false),
                    (6,'Повседневное HR','HR','a',false),
                    (7,'УС закрыт','Управляющий','closed',false),
                    (8,'УС В','Управляющий','c',false),
                    (9,'Админ','Администратор','',true);
                    INSERT INTO restaurants (key,name,territory_manager_id,force_status)
                    VALUES ('a','А',1,null),('b','Б',1,null),('c','В',1,null),('d','Д',2,null),
                    ('office','Офис',1,null),('closed','Закрыт',1,'temporarily_closed');
                """)
                app = web.Application()
                app.add_routes(p.routes)
                native.register_wokker_native(app)
                async def actor(req):
                    return {"user_id":int(req.headers["Authorization"].split()[-1])}, None
                async def native_actor(req, secret):
                    auth = req.headers.get("Authorization", "")
                    if not auth.startswith("Bearer fixture-"):
                        return None
                    row = await pool.fetchrow(
                        "SELECT user_id,position,restaurant_key,is_super_admin FROM users WHERE user_id=$1", int(auth.split("-")[-1]))
                    return dict(row) if row else None

                with (patch.object(p,"get_auth_user",actor), patch.object(p.db,"get_pool",return_value=pool),
                      patch.object(native,"_secret",return_value=b"synthetic_only"),
                      patch.object(native,"_native_user",native_actor),
                      patch.object(native,"home_access",return_value={"tiles":["orders"]})):
                    async with TestClient(TestServer(app)) as client:
                        async def send(who, action, body, status=200, file=False):
                            headers={"Authorization":f"Bearer {who}"} if who is not None else {}
                            async with client.post("/api/orders/"+action,json=body,headers=headers) as res:
                                accepted=status if isinstance(status,tuple) else (status,)
                                assert res.status in accepted, (action,res.status,await res.text())
                                assert res.headers["Cache-Control"] == "no-store"
                                return await res.read() if file else (await res.json()).get("data")

                        await send(None,"setup",{},401)
                        await send(6,"setup",{},403)
                        await send(7,"setup",{},403)
                        await send(2,"configure",{},403)
                        catalog=[{"sku":"RICE","name":"Рис","unit":"кг"}]
                        sup=(await send(1,"configure",{"action":"create","name":"Поставщик 1","items":catalog}))["id"]
                        sup2=(await send(1,"configure",{"action":"create","name":"Поставщик 2","items":catalog}))["id"]
                        a=(await send(1,"configure",{"action":"grant","supplier":sup,"label":"Контакт А"}))["token"]
                        b=(await send(1,"configure",{"action":"grant","supplier":sup2,"label":"Контакт Б"}))["token"]
                        assert (await send(a,"setup",{}))["supplier_access"] == [sup]
                        assert not (await send(a,"setup",{}))["can_route"]
                        await send(a,"territory_queue",{},403)
                        assert "token" not in (await send(1,"configure",{"action":"accounts","supplier":sup}))[0]
                        base={"supplier":sup,"date":p.today().isoformat()}
                        assert await send(a,"supplier",base) == []
                        await send(b,"supplier",base,403)
                        await send(a,"summary",base,403)
                        await send(3,"form",{**base,"restaurant":"b"},403)
                        assert [i["key"] for i in (await send(3,"setup",{}))["restaurants"]] == ["a"]
                        assert [i["key"] for i in (await send(1,"setup",{}))["territory"]] == ["a","b","c"]
                        async def race():
                            async with client.post("/api/orders/submit",json={**base,"restaurant":"a","quantities":{"RICE":"2,5"}},
                                                   headers={"Authorization":"Bearer 3"}) as res:
                                await res.read()
                                return res.status
                        assert sorted(await asyncio.gather(race(),race())) == [200,409]
                        await send(4,"submit",{**base,"restaurant":"b","quantities":{"RICE":"3"}})
                        await send(5,"submit",{**base,"restaurant":"d","quantities":{"RICE":"9"}})
                        summary=await send(1,"summary",base)
                        assert summary["totals"] == {"RICE":"5.5"}
                        assert [i["key"] for i in summary["missing"]] == ["c"]
                        assert (await send(3,"form",{**base,"restaurant":"a"}))["locked"]
                        result=await send(1,"territory_queue",{})
                        queue=result["orders"]
                        assert (queue[0]["expected_count"],queue[0]["missing_count"])==(3,1)
                        assert result["metrics"]=={"review_waiting":1,"review_ready":0,"approved":0}
                        assert (await send(1,"territory_queue",{"search":"ПоСтАвЩиК 1","date":base["date"]}))==result
                        for filters in ({"search":"%"},{"date":"2000-01-01"}):
                            assert (await send(1,"territory_queue",filters))["orders"]==[]
                        assert (await send(1,"territory_queue",{"offset":100}))["metrics"]==result["metrics"]
                        await send(9,"territory_queue",{},403)
                        await send(9,"summary",base,403)
                        assert [(r["supplier"],r["received"],r["status"]) for r in queue]==[(sup,2,"submitted")]
                        assert (await send(2,"territory_queue",{}))["orders"][0]["received"]==1
                        await send(3,"territory_queue",{},403)
                        assert (await send(1,"territory_queue",{"status":"delivered"}))["orders"]==[]
                        own = (await send(3,"history",{"restaurant":"b"}))["orders"]
                        assert [(r["restaurant"],r["status"],r["positions"]) for r in own]==[("a","submitted",1)]
                        await send(2,"history",{},403)
                        await send(a,"history",{},403)
                        await send(1,"mark_sent",base,409)
                        assert (await send(2,"summary",base))["totals"] == {"RICE":"9"}
                        await send(3,"adjust",{**base,"restaurant":"a"},403)
                        await send(1,"adjust",{**base,"restaurant":"b","revision":summary["revision"]-1},409)
                        await send(1,"adjust",{**base,"restaurant":"b","revision":summary["revision"],
                                              "quantities":{"RICE":"4"},"note":"Уточнение"})
                        summary=await send(1,"summary",base)
                        assert summary["totals"] == {"RICE":"6.5"}
                        assert summary["orders"][1]["original"] == {"RICE":"3"}
                        await send(1,"finalize",{**base,"revision":summary["revision"]},409)
                        await send(8,"submit",{**base,"restaurant":"c","quantities":{}})
                        summary=await send(1,"summary",base)
                        assert not summary["missing"]
                        assert (await send(1,"territory_queue",{}))["metrics"]["review_ready"]==1
                        assert summary["orders"][2]["quantities"] == {}
                        await send(1,"export",base,409)
                        await send(1,"finalize",{**base,"revision":summary["revision"]})
                        assert (await send(3,"history",{}))["orders"][0]["status"]=="approved"
                        assert (await send(1,"territory_queue",{}))["orders"]==[]
                        approved=await send(1,"territory_queue",{"status":"approved"})
                        assert approved["orders"][0]["status"]=="approved"
                        assert approved["metrics"]["approved"]==1
                        assert (await send(8,"history",{}))["orders"][0]["status"]=="not_needed"
                        await send(1,"export",base,file=True)
                        assert not (await send(1,"summary",base))["sent"]
                        await send(3,"mark_sent",base,403)
                        await send(2,"mark_sent",base,409)
                        await send(1,"mark_sent",base)
                        marked = await pool.fetchval("SELECT sent_at FROM procurement_batches WHERE sent_by=1")
                        await send(1,"mark_sent",base)
                        assert await pool.fetchval("SELECT sent_at FROM procurement_batches WHERE sent_by=1")==marked
                        assert (await send(3,"history",{}))["orders"][0]["status"]=="sent"
                        assert (await send(1,"territory_queue",{"status":"delivered"}))["orders"][0]["status"]=="sent"
                        assert (await send(8,"history",{}))["orders"][0]["status"]=="not_needed"
                        await send(1,"adjust",{**base,"revision":summary["revision"]+1},409)
                        assert await send(a,"supplier",base) == []
                        await send(2,"share",base,409)
                        await send(1,"share",base)
                        await send(1,"share",base)
                        finalized=await send(a,"supplier",base)
                        assert len(finalized)==1 and finalized[0]["totals"] == {"RICE":"6.5"}
                        assert "note" not in finalized[0]["orders"][1]
                        assert "original" not in finalized[0]["orders"][1]
                        blob=await send(1,"export",base,file=True)
                        assert load_workbook(BytesIO(blob))["Сводная"]["D3"].value == 6.5
                        blob=await send(a,"supplier_export",{**base,"batch":finalized[0]["id"]},file=True)
                        assert load_workbook(BytesIO(blob))["По ресторанам"]["E4"].value == 4
                        await send(b,"supplier_export",{**base,"batch":finalized[0]["id"]},403)
                        accounts=await send(1,"configure",{"action":"accounts","supplier":sup})
                        await send(1,"configure",{"action":"revoke","supplier":sup,"id":accounts[0]["id"]})
                        await send(a,"supplier",base,401)
                        package=fixture_package()
                        template=package["suppliers"][0]
                        template["headers"].append("Цена")
                        for item in template["items"]:
                            item["cells"].append("4.68" if item["sku"]=="same1" else "")
                        preview=await send(1,"configure",{"action":"preview_import","package":package})
                        assert preview==[{"name":"Тестовый бланк","active":2,"hidden":1,"without_unit":1}]
                        assert not await send(1,"configure",{"action":"templates"})
                        await send(3,"configure",{"action":"import","package":package},403)
                        await send(1,"configure",{"action":"import","package":package})
                        tid=(await send(1,"configure",{"action":"templates"}))[0]["id"]
                        cat=await send(1,"configure",{"action":"catalog","supplier":sup2})
                        await send(1,"configure",{"action":"bind","supplier":sup2,"template_id":tid,"version":cat["version"]})
                        cat=await send(1,"configure",{"action":"catalog","supplier":sup2})
                        assert cat["template_id"]==tid and len(cat["items"])==3
                        assert cat["items"][0]["price"]=="4.68"
                        await send(1,"configure",{"action":"map_restaurants","supplier":sup2,"version":cat["version"],"restaurants":["a","a"]},400)
                        await send(1,"configure",{"action":"map_restaurants","supplier":sup2,"version":cat["version"],"restaurants":["a","closed"]},400)
                        await send(1,"configure",{"action":"map_restaurants","supplier":sup2,"version":cat["version"],"restaurants":["a","b"]})
                        cat=await send(1,"configure",{"action":"catalog","supplier":sup2})
                        await pool.execute("""UPDATE restaurants SET org='Тест ООО', address='Новый адрес', phone='НОВЫЙ'
                            WHERE key='a'; INSERT INTO procurement_receiving (restaurant_key,window_text,actor_id)
                            VALUES ('a','09:00–13:00',1)""")
                        base2={**base,"supplier":sup2}
                        form=await send(3,"form",{**base2,"restaurant":"a"})
                        await send(3,"submit",{**base2,"restaurant":"a","version":form["version"],"quantities":{"same1":"2к"}})
                        update={"action":"edit_item","supplier":sup2,"version":cat["version"],"sku":"same1",
                                "name":"Новый товар","unit":"шт","article":"010","hidden":False,"price":"7,5"}
                        await send(2,"configure",update,403)
                        await send(1,"configure",{**update,"price":"-1"},400)
                        await send(1,"configure",{**update,"price":"1.234"},400)
                        await send(1,"configure",update)
                        await send(1,"configure",update,409)
                        new=await send(1,"configure",{"action":"catalog","supplier":sup2})
                        assert new["items"][0]["name"]=="Новый товар" and new["items"][0]["price"]=="7.50"
                        assert await pool.fetchval("SELECT count(*) FROM procurement_catalog_audit")==1
                        s2=await send(1,"summary",base2)
                        assert s2["catalog"][0]["name"]=="Товар" and s2["catalog"][0]["price"]=="4.68"
                        await send(1,"finalize",{**base2,"revision":s2["revision"],"allow_incomplete":True})
                        # Receiving is entered/changed in the restaurant directory after approval.
                        # Model an existing approval with no stored hours as in the reported case.
                        await pool.execute("""UPDATE procurement_batches
                            SET final_snapshot=jsonb_set(final_snapshot-'header_contacts','{routing,a,window}','""'::jsonb)
                            WHERE supplier_id=$1""",sup2)
                        await pool.execute("UPDATE procurement_receiving SET window_text='10:00–14:00' WHERE restaurant_key='a'")
                        binary=await send(1,"export",base2,file=True)
                        xlsx=load_workbook(BytesIO(binary))
                        assert xlsx["Заказ"]["A8"].value=="007"
                        assert xlsx["Заказ"]["D8"].value=="4.68"
                        assert xlsx["Заказ"]["E3"].value=="А"
                        assert [xlsx["Заказ"][f"E{row}"].value for row in (4,5,6)]==["Новый адрес","10:00–14:00","НОВЫЙ"]
                        assert await pool.fetchval("SELECT final_snapshot #>> '{routing,a,window}' FROM procurement_batches WHERE supplier_id=$1",sup2)==""
                        assert xlsx["Заказ"]["E8"].value=="2к"
                        assert xlsx.sheetnames==["Заказ"]
                        await pool.execute("UPDATE procurement_receiving SET window_text='11:00–15:00' WHERE restaurant_key='a'")
                        await send(1,"mark_sent",base2)
                        assert await pool.fetchval("SELECT final_snapshot #>> '{routing,a,window}' FROM procurement_batches WHERE supplier_id=$1",sup2)=="11:00–15:00"
                        assert await pool.fetchval("SELECT final_snapshot->>'header_contacts' FROM procurement_batches WHERE supplier_id=$1",sup2)=="true"
                        await pool.execute("UPDATE restaurants SET address='Изменённый адрес' WHERE key='a'")
                        await pool.execute("UPDATE procurement_receiving SET window_text='12:00–16:00' WHERE restaurant_key='a'")
                        latest=load_workbook(BytesIO(await send(1,"export",base2,file=True)))["Заказ"]
                        assert latest["E4"].value=="Новый адрес" and latest["E5"].value=="11:00–15:00" and latest["E8"].value=="2к"
                        # Historical sent order without the format marker still renders as sent.
                        await pool.execute("UPDATE procurement_batches SET final_snapshot=final_snapshot-'header_contacts' WHERE supplier_id=$1",sup2)
                        historical=load_workbook(BytesIO(await send(1,"export",base2,file=True)))["Заказ"]
                        assert historical["E7"].value=="2к" and historical["E6"].value=="Кол-во"
                        # A batch and a second manager's form already exist when the block is set.
                        future={**base2,"date":(p.today()+p.timedelta(days=1)).isoformat()}
                        form1=await send(3,"form",{**future,"restaurant":"a"})
                        assert form1["catalog"][0]["price"]=="7.50"
                        await send(3,"submit",{**future,"restaurant":"a","version":form1["version"],"quantities":{"same1":"3 к"}})
                        stale=await send(4,"form",{**future,"restaurant":"b"})
                        current=await send(1,"configure",{"action":"catalog","supplier":sup2})
                        stop={"action":"set_block","supplier":sup2,"sku":"same1","version":current["version"],"blocked":True}
                        await send(4,"configure",stop,403)
                        blocked_card=await send(1,"configure",stop)
                        assert blocked_card["ok"] and blocked_card["item"]["sku"]=="same1"
                        assert blocked_card["item"]["blocked"] is True and blocked_card["version"]!=stop["version"]
                        await send(1,"configure",stop,409)
                        fresh=await send(4,"form",{**future,"restaurant":"b"})
                        assert "same1" not in {r["sku"] for r in fresh["catalog"]}
                        await send(4,"submit",{**future,"restaurant":"b","version":stale["version"],"quantities":{"same1":"2 к"}},409)
                        existing=await send(3,"form",{**future,"restaurant":"a"})
                        assert existing["quantities"]=={"same1":"3 к"}
                        sum3=await send(1,"summary",future)
                        amend={**future,"restaurant":"a","revision":sum3["revision"],"note":"Проверка"}
                        await send(1,"adjust",{**amend,"quantities":{"same1":"4 к"}},409)
                        await send(1,"adjust",{**amend,"quantities":{"same1":"1 б"}},409)
                        await send(1,"adjust",{**amend,"quantities":{"same1":"2 к"}})
                        sum3=await send(1,"summary",future)
                        assert sum3["orders"][0]["original"]=={"same1":"3 к"} and sum3["totals"]=={"same1":"2 к"}
                        current=await send(1,"configure",{"action":"catalog","supplier":sup2})
                        assert current["version"]==blocked_card["version"]
                        unblocked=await send(1,"configure",{**stop,"version":blocked_card["version"],"blocked":False})
                        assert unblocked["item"]["blocked"] is False
                        assert unblocked["version"]==stop["version"]
                        await send(4,"submit",{**future,"restaurant":"b","version":stale["version"],"quantities":{"same1":"2 к"}})
                        sum3=await send(1,"summary",future)
                        assert sum3["totals"]=={"same1":"4 к"}
                        assert await pool.fetchval("SELECT count(*) FROM procurement_item_blocks")==0
                        assert await pool.fetchval("SELECT count(*) FROM procurement_catalog_audit")==3
                        other=(await send(1,"configure",{"action":"create_from_template","template_id":tid,"name":"Компания Б"}))["id"]
                        day2=(p.today()+p.timedelta(days=8)).isoformat()
                        tours=await send(1,"supplier_routes",{})
                        assert {r["key"] for r in tours[0]["restaurants"]}=={"a","b","c","d"}
                        await send(3,"save_supplier_routes",{"template":tid,"restaurants":{"a":other}},403)
                        await send(2,"save_supplier_routes",{"template":tid,"restaurants":{"a":other}},403)
                        assert (await send(9,"setup",{}))["can_route"]
                        assert (await send(2,"setup",{}))["can_route"]
                        assert {r["key"] for r in (await send(2,"supplier_routes",{}))[0]["restaurants"]}=={"d"}
                        await send(9,"save_supplier_routes",{"template":tid,"restaurants":{"closed":other}},403)
                        await send(9,"save_supplier_routes",{"template":tid,"restaurants":{"d":other}})
                        assert other in await send(5,"supplier_choices",{"restaurant":"d","date":day2})
                        assert all("restaurant_count" not in company for company in (await send(2,"setup",{}))["suppliers"])
                        await send(1,"save_supplier_routes",{"template":tid,"restaurants":{"c":sup}},409)
                        await send(1,"save_supplier_routes",{"template":tid,"restaurants":{"c":other}})
                        first=(await send(1,"supplier_routes",{}))[0]["restaurants"][0]["supplier"]
                        assert first!=other
                        assert other not in await send(3,"supplier_choices",{"restaurant":"a","date":day2})
                        assert other in await send(8,"supplier_choices",{"restaurant":"c","date":day2})
                        await send(3,"form",{"supplier":other,"restaurant":"a","date":day2},403)
                        order2={"supplier":other,"restaurant":"c","date":day2}
                        f2=await send(8,"form",order2)
                        await send(8,"submit",{**order2,"version":f2["version"],"quantities":{"same1":"3 к"}})
                        chosen_summary=await send(1,"summary",{"supplier":other,"date":day2})
                        assert chosen_summary["totals"]=={"same1":"3 к"} and chosen_summary["missing"]==[]
                        routed_queue=await send(1,"territory_queue",{"search":"Компания","date":day2})
                        assert routed_queue["metrics"]=={"review_waiting":0,"review_ready":1,"approved":0}
                        routed=routed_queue["orders"][0]
                        assert (routed["received"],routed["expected_count"],routed["missing_count"])==(1,1,0)
                        other_summary=await send(1,"summary",{"supplier":first,"date":day2})
                        assert {r["key"] for r in other_summary["missing"]}=={"a","b"}
                        # A one-off column must not change the default or duplicate a response.
                        manual_day=(p.today()+p.timedelta(days=12)).isoformat()
                        manual_batch={"supplier":other,"date":manual_day}
                        manual_summary=await send(1,"summary",manual_batch)
                        assert {r["key"] for r in manual_summary["addable_restaurants"]}=={"a","b"}
                        payload={**manual_batch,"revision":0,"changes":{"a":{"same1":"3 к"}}}
                        await send(1,"matrix_save",payload,409)
                        await send(1,"matrix_save",{**payload,"manual_restaurants":["d"],"changes":{"d":{"same1":"1 к"}}},403)
                        assert (await send(1,"summary",manual_batch))["orders"]==[]
                        await send(1,"matrix_save",{**payload,"manual_restaurants":["a"]})
                        seen=await send(3,"form",{**manual_batch,"restaurant":"a"})
                        assert seen["created_by_territory"] and seen["quantities"]=={"same1":"3 к"}
                        assert first in await send(3,"supplier_choices",{"restaurant":"a","date":day2})
                        assert first not in await send(3,"supplier_choices",{"restaurant":"a","date":manual_day})
                        await send(1,"matrix_save",{"supplier":first,"date":day2,"revision":0,
                            "manual_restaurants":["c"],"changes":{"c":{"same1":"1 к"}}},409)
                        race_day=(p.today()+p.timedelta(days=13)).isoformat()
                        race_form=await send(4,"form",{"supplier":first,"date":race_day,"restaurant":"b"})
                        await asyncio.gather(
                            send(4,"submit",{"supplier":first,"date":race_day,"restaurant":"b",
                                "version":race_form["version"],"quantities":{"same1":"1 к"}},(200,403)),
                            send(1,"matrix_save",{"supplier":other,"date":race_day,"revision":0,
                                "manual_restaurants":["b"],"changes":{"b":{"same1":"1 к"}}},(200,409)))
                        assert await pool.fetchval("SELECT count(*) FROM procurement_orders WHERE restaurant_key='b' AND delivery_date=$1",
                            p.order_date(race_day))==1
                        await send(1,"save_supplier_routes",{"template":tid,"restaurants":{"c":first}})
                        assert other in await send(8,"supplier_choices",{"restaurant":"c","date":day2})
                        assert (await send(8,"form",order2))["locked"]
                        await send(8,"submit",{**order2,"supplier":first,"version":f2["version"],"quantities":{"same1":"3 к"}},403)
                        archive={"action":"archive_supplier","supplier":first,"replacement":other}
                        preview={"action":"archive_preview","supplier":first}
                        await send(2,"configure",preview,403)
                        result=await send(9,"configure",preview)
                        assert result["affected_count"]==3
                        assert {"id":other,"name":"Компания Б"} in result["replacement_options"]
                        assert await pool.fetchval("SELECT archived_at FROM procurement_suppliers WHERE id=$1",first) is None
                        assert sup not in {r["id"] for r in result["replacement_options"]}
                        companies={r["id"]:r["restaurant_count"] for r in (await send(9,"setup",{}))["suppliers"]}
                        assert (companies[first],companies[other])==(3,1)
                        await send(2,"configure",archive,403)
                        await send(1,"configure",{**archive,"replacement":sup},409)
                        await send(1,"configure",archive)
                        assert (await send(1,"configure",{"action":"catalog","supplier":first}))["archived"]
                        new_choices=await send(3,"supplier_choices",{"restaurant":"a","date":day2})
                        assert first not in new_choices and other in new_choices
                        routing=await send(3,"supplier_choices",{"restaurant":"a","date":future["date"],"detail":True})
                        assert first in routing["ids"] and other not in routing["ids"]
                        assert routing["locked"]==[{"supplier":first,"name":"Поставщик 2"}]
                        await send(3,"submit",{**future,"restaurant":"a","quantities":{}},403)
                        await send(3,"supplier_choices",{"restaurant":"b","date":future["date"],"detail":True},403)
                        await send(3,"submit",{"supplier":first,"restaurant":"a","date":day2,"quantities":{}},403)
                        assert (await send(1,"summary",future))["totals"]=={"same1":"4 к"}
                        # An archived supplier still permits a local cancellation.
                        archived=await send(1,"summary",future)
                        cancel={**future,"restaurant":"b","revision":archived["revision"]}
                        await send(4,"cancel_restaurant_order",cancel,403)
                        await send(1,"cancel_restaurant_order",{**cancel,"restaurant":"d"},403)
                        await send(1,"cancel_restaurant_order",{**cancel,"revision":0},409)
                        assert (await send(1,"cancel_restaurant_order",cancel))["changed"]
                        assert not (await send(1,"cancel_restaurant_order",cancel))["changed"]
                        archived=await send(1,"summary",future)
                        assert archived["totals"]=={"same1":"2 к"}
                        assert next(o for o in archived["orders"] if o["key"]=="b")["original"]=={"same1":"2 к"}
                        cancelled_order=next(o for o in (await send(4,"history",{}))["orders"]
                            if o["status"]=="cancelled" and o["supplier"]==first and o["date"]==future["date"])
                        assert (await send(4,"form",{**future,"restaurant":"b","batch":cancelled_order["batch"]}))["cancelled"]
                        fresh_supplier={**future,"supplier":other,"restaurant":"b"}
                        choice=await send(4,"supplier_choices",{"restaurant":"b","date":future["date"],"detail":True})
                        assert not choice["locked"] and any(o["id"]==other for o in choice["available"])
                        repeat=await send(4,"form",fresh_supplier)
                        assert not repeat["locked"] and repeat["quantities"]=={}
                        await send(4,"submit",{**fresh_supplier,"version":repeat["version"],"quantities":{"same1":"3 к"}},409)
                        await send(4,"submit",{**fresh_supplier,"version":repeat["version"],"replacement_of":repeat["replacement_of"],
                            "quantities":{"same1":"3 к"}})
                        assert (await send(4,"form",fresh_supplier))["quantities"]=={"same1":"3 к"}

                        assert (await send(3,"form",{**future,"restaurant":"a"}))["locked"]
                        assert (await send(8,"history",{}))["orders"][0]["supplier"]==other
                        assert await pool.fetchval("SELECT count(*) FROM admin_audit WHERE action='procurement_supplier_archive'")==1
                        await send(1,"configure",{"action":"restore_supplier","supplier":first})
                        assert not (await send(1,"configure",{"action":"catalog","supplier":first}))["archived"]
                        restored_choices=await send(3,"supplier_choices",{"restaurant":"a","date":day2})
                        assert first not in restored_choices and other in restored_choices
                        just_template=fixture_package()
                        just_template["suppliers"][0]["name"]="Только бланк овощей"
                        await send(1,"configure",{"action":"import","package":just_template,"templates_only":True})
                        assert any(t["name"]=="Только бланк овощей" for t in await send(1,"configure",{"action":"templates"}))
                        assert all(s["name"]!="Только бланк овощей" for s in (await send(1,"setup",{}))["suppliers"])

                        # Explicit archive without replacement leaves affected restaurants unassigned.
                        async def remove(supplier):
                            return await send(9,"configure",{"action":"archive_supplier","supplier":supplier,
                                "replacement":None,"without_replacement":True})
                        await send(9,"configure",{"action":"archive_supplier","supplier":other,"replacement":None},400)
                        await remove(other)
                        disabled=(await send(9,"supplier_routes",{}))[0]
                        assert disabled["default"] is None
                        assert all(r["supplier"] is None for r in disabled["restaurants"])
                        assert not ({first,other} & set(await send(8,"supplier_choices",{"restaurant":"c","date":future["date"]})))
                        await send(8,"form",{**order2,"supplier":first,"date":future["date"]},403)
                        assert (await send(8,"form",order2))["locked"]
                        assert (await send(1,"summary",order2))["missing"]==[]
                        await send(9,"save_supplier_routes",{"template":tid,"restaurants":{"c":first}})
                        await send(9,"configure",{"action":"restore_supplier","supplier":other})
                        restored={r["key"]:r["supplier"] for r in (await send(9,"supplier_routes",{}))[0]["restaurants"]}
                        assert restored["c"]==first and restored["a"]==other
                        # Standalone companies can be removed without deleting sent orders or exports.
                        assert await send(9,"configure",{"action":"archive_preview","supplier":sup})=={
                            "replacement_options":[],"affected_count":4}
                        await remove(sup)
                        assert sup not in await send(3,"supplier_choices",{"restaurant":"a","date":day2})
                        assert (await send(3,"form",{**base,"restaurant":"a"}))["locked"]
                        assert await send(1,"export",base,file=True)
                        # The only vendor of a template can be archived; a later vendor is opt-in.
                        unique=(await send(1,"configure",{"action":"create_from_template","template_id":
                            next(t["id"] for t in await send(1,"configure",{"action":"templates"}) if t["name"]=="Только бланк овощей"),"name":"Единственная компания"}))["id"]
                        sole_tid=(await send(1,"configure",{"action":"catalog","supplier":unique}))["template_id"]
                        assert await send(9,"configure",{"action":"archive_preview","supplier":unique})=={
                            "replacement_options":[],"affected_count":4}
                        await remove(unique)
                        empty=next(g for g in await send(9,"supplier_routes",{}) if g["id"]==sole_tid)
                        assert empty["companies"]==[] and all(r["supplier"] is None for r in empty["restaurants"])
                        newcomer=(await send(9,"configure",{"action":"create_from_template","template_id":sole_tid,
                            "name":"Новая единственная компания"}))["id"]
                        assert newcomer not in await send(3,"supplier_choices",{"restaurant":"a","date":day2})
                        await send(9,"save_supplier_routes",{"template":sole_tid,"restaurants":{"a":newcomer}})
                        assert newcomer in await send(3,"supplier_choices",{"restaurant":"a","date":day2})
                        assert newcomer not in await send(4,"supplier_choices",{"restaurant":"b","date":day2})

                        # The matrix can add an order on behalf of a restaurant, preserve the
                        # employee's original quantities, and safely move the entire batch.
                        sid=(await send(1,"configure",{"action":"create","name":"Матрица ТУ","items":catalog}))["id"]
                        day3=(p.today()+p.timedelta(days=3)).isoformat()
                        day4=(p.today()+p.timedelta(days=4)).isoformat()
                        day5=(p.today()+p.timedelta(days=5)).isoformat()
                        edit={"supplier":sid,"date":day3}
                        await send(3,"submit",{**edit,"restaurant":"a","quantities":{"RICE":"1.5"}})
                        state=await send(1,"summary",edit)
                        await send(3,"matrix_save",{**edit,"revision":state["revision"],"changes":{"a":{"RICE":"4"}}},403)
                        await send(1,"matrix_save",{**edit,"revision":state["revision"],"changes":{"d":{"RICE":"3"}}},403)
                        # Invalid second row rolls back the entire change including attribution.
                        await send(1,"matrix_save",{**edit,"revision":state["revision"],"changes":{"a":{"RICE":"3"},"b":{"BAD":"1"}}},400)
                        assert (await send(1,"summary",edit))["totals"]=={"RICE":"1.5"}
                        await send(1,"matrix_save",{**edit,"revision":state["revision"],"changes":{"a":{"RICE":"3"},"b":{"RICE":"5"}}})
                        added=await send(4,"form",{**edit,"restaurant":"b"})
                        assert added["created_by_territory"] and added["quantities"]=={"RICE":"5"}
                        original=await send(3,"form",{**edit,"restaurant":"a"})
                        assert original["adjusted_by_territory"] and original["quantities"]=={"RICE":"3"}
                        assert (await send(1,"summary",edit))["orders"][0]["original"]=={"RICE":"1.5"}
                        await send(1,"move_delivery",{**edit,"revision":0,"new_date":day4},409)
                        state=await send(1,"summary",edit)
                        await send(1,"finalize",{**edit,"revision":state["revision"],"allow_incomplete":True,"matrix":True})
                        state=await send(1,"summary",edit)
                        await send(1,"matrix_save",{**edit,"revision":state["revision"],"changes":{"a":{"RICE":"2"}}})
                        state=await send(1,"summary",edit)
                        assert not state["finalized"]
                        await send(1,"finalize",{**edit,"revision":state["revision"],"allow_incomplete":True,"matrix":True})
                        state=await send(1,"summary",edit)
                        await send(1,"matrix_send",edit,409) # no vendor access
                        await send(3,"submit",{**edit,"date":day5,"restaurant":"a","quantities":{"RICE":"1"}})
                        await send(1,"move_delivery",{**edit,"revision":state["revision"],"new_date":day5},409)
                        await send(1,"move_delivery",{**edit,"revision":state["revision"],"new_date":day4})
                        moved={**edit,"date":day4}
                        assert not (await send(1,"summary",edit))["orders"]
                        state=await send(1,"summary",moved)
                        assert state["totals"]=={"RICE":"7"} and not state["finalized"]
                        assert (await send(4,"form",{**moved,"restaurant":"b"}))["created_by_territory"]
                        assert next(o for o in (await send(4,"history",{}))["orders"] if o["supplier"]==sid)["date"]==day4
                        assert await pool.fetchval("SELECT count(*) FROM procurement_delivery_audit")==1
                        assert len((await send(1,"territory_queue",{"supplier":sid,"restaurant":"b","from_date":day4,"to_date":day4}))["orders"])==1
                        assert not (await send(1,"territory_queue",{"supplier":sid,"from_date":day3,"to_date":day3}))["orders"]
                        await send(1,"finalize",{**moved,"revision":state["revision"],"allow_incomplete":True,"matrix":True})
                        token=(await send(1,"configure",{"action":"grant","supplier":sid,"label":"Кабинет ТУ тест"}))["token"]
                        await send(1,"matrix_send",moved)
                        sent=await send(token,"supplier",moved)
                        assert sent[0]["totals"]=={"RICE":"7"} and "created_by_territory" not in sent[0]["orders"][1]
                        state=await send(1,"summary",moved)
                        assert state["sent"] and state["shared"] and not state["editable"]
                        await send(1,"move_delivery",{**moved,"revision":state["revision"],"new_date":day3},409)
                        await send(1,"matrix_save",{**moved,"revision":state["revision"],"changes":{"a":{}}},409)
                        sent_cancel={**moved,"restaurant":"b","revision":state["revision"]}
                        await send(1,"cancel_restaurant_order",sent_cancel,409)
                        await send(1,"cancel_restaurant_order",{**sent_cancel,"confirm_dispatched":True})
                        assert (await send(1,"summary",moved))["totals"]=={"RICE":"2"}
                        assert (await send(token,"supplier",moved))[0]==sent[0]
                        published=load_workbook(BytesIO(await send(1,"export",moved,file=True)))
                        assert published["Сводная"]["D3"].value==7
                        hist=await send(4,"history",{})
                        previous=next(o for o in hist["orders"] if o["supplier"]==sid and o["status"]=="cancelled")
                        again={**moved,"restaurant":"b"}
                        fresh=await send(4,"form",again)
                        assert not fresh["locked"] and fresh["replacement_of"]==previous["batch"]
                        data={**again,"version":fresh["version"],"replacement_of":fresh["replacement_of"],"quantities":{"RICE":"4"}}
                        await asyncio.gather(*(send(4,"submit",data,(200,409)) for _ in range(2)))
                        new_orders=(await send(1,"territory_queue",{"supplier":sid,"date":day4,"status":"review"}))["orders"]
                        assert len(new_orders)==1 and new_orders[0]["replacement"]
                        repeat_batch={**moved,"batch":new_orders[0]["batch"]}
                        repeat_review=await send(1,"summary",repeat_batch)
                        assert repeat_review["totals"]=={"RICE":"4"} and repeat_review["missing"]==[]
                        assert not repeat_review["sent"] and not repeat_review["movable"]
                        await send(2,"summary",repeat_batch,404)
                        await send(4,"form",{**again,"batch":previous["batch"]})
                        await send(3,"form",{**moved,"restaurant":"a","batch":new_orders[0]["batch"]},404)
                        await send(1,"finalize",{**repeat_batch,"revision":repeat_review["revision"],"matrix":True})
                        await send(1,"matrix_send",repeat_batch)
                        supplier_views=await send(token,"supplier",moved)
                        assert supplier_views[0]==sent[0]
                        assert supplier_views[1]["replacement"] and supplier_views[1]["totals"]=={"RICE":"4"}



                        # Product placement is supplier-specific. Existing batches keep
                        # both their item row and quantities even after an admin moves it.
                        older={"supplier":newcomer,"date":day4}
                        newer={"supplier":newcomer,"date":day5}
                        before=await send(3,"form",{**older,"restaurant":"a"})
                        await send(3,"submit",{**older,"restaurant":"a","version":before["version"],"quantities":{"same1":"3"}})
                        cat=await send(1,"configure",{"action":"catalog","supplier":newcomer})
                        assert cat["excel"]=={"sheet":"Заказ","min_row":7,"max_row":800,"has_price":False}
                        assert next(x for x in cat["items"] if x["sku"]=="same1")["row"]==7
                        payload={"action":"edit_item","supplier":newcomer,"version":cat["version"],
                                 "sku":"same1","name":"Товар","unit":"кг","article":"007","hidden":False}
                        for invalid in (6,801,True,"12"):
                            await send(1,"configure",{**payload,"row":invalid},400)
                        await send(1,"configure",{**payload,"row":8},409)
                        await send(1,"configure",{**payload,"row":9},409) # hidden rows are still occupied
                        await send(2,"configure",{**payload,"row":12},403)
                        await send(1,"configure",{**payload,"row":12})
                        await send(1,"configure",{**payload,"row":14},409)
                        approved=await send(1,"configure",{"action":"catalog","supplier":newcomer})
                        assert next(x for x in approved["items"] if x["sku"]=="same1")["row"]==12
                        template_items=await pool.fetchval("SELECT items->0->>'row' FROM procurement_templates WHERE id=$1",sole_tid)
                        assert template_items=="7"
                        audit=await pool.fetchval("""SELECT new_card->>'row' FROM procurement_catalog_audit
                            WHERE supplier_id=$1 AND sku='same1'""",newcomer)
                        assert audit=="12"
                        newform=await send(3,"form",{**newer,"restaurant":"a"})
                        await send(3,"submit",{**newer,"restaurant":"a","version":newform["version"],"quantities":{"same1":"5"}})
                        for batch_data,row,qty in ((older,7,3),(newer,12,5)):
                            summ=await send(1,"summary",batch_data)
                            await send(1,"finalize",{**batch_data,"revision":summ["revision"],"allow_incomplete":True})
                            ws=load_workbook(BytesIO(await send(1,"export",batch_data,file=True)))["Заказ"]
                            assert ws.cell(row+1,2).value=="Товар" and ws.cell(row+1,4).value==qty
                            assert ws.cell(13 if row==7 else 8,2).value is None
                        catalog_before=await send(1,"configure",{"action":"catalog","supplier":newcomer})
                        add={"action":"add_item","supplier":newcomer,"version":catalog_before["version"],
                             "name":"Новая упаковка","article":"00077","unit":"коробка","row":11}
                        await send(2,"configure",add,403)
                        await send(1,"configure",{**add,"row":12},409)
                        await send(1,"configure",{**add,"row":9},409)
                        await send(1,"configure",{**add,"row":6},400)
                        await send(1,"configure",{**add,"unit":""},400)
                        await send(1,"configure",{**add,"price":"7,5"},400)
                        item=(await send(1,"configure",add))["sku"]
                        await send(1,"configure",add,409)
                        assert len(item)==40
                        saved=await send(1,"configure",{"action":"catalog","supplier":newcomer})
                        assert next(r for r in saved["items"] if r["sku"]==item)["row"]==11
                        assert item not in {r["sku"] for r in (await send(3,"form",{**older,"restaurant":"a"}))["catalog"]}
                        tomorrow={"supplier":newcomer,"date":(p.today()+p.timedelta(days=9)).isoformat()}
                        open_form=await send(3,"form",{**tomorrow,"restaurant":"a"})
                        assert item in {r["sku"] for r in open_form["catalog"]}
                        block={"action":"set_block","supplier":newcomer,"sku":item,"version":saved["version"],"blocked":True}
                        await send(1,"configure",block)
                        assert item not in {r["sku"] for r in (await send(3,"form",{**tomorrow,"restaurant":"a"}))["catalog"]}
                        await send(3,"submit",{**tomorrow,"restaurant":"a","version":open_form["version"],"quantities":{item:"2"}},409)
                        saved=await send(1,"configure",{"action":"catalog","supplier":newcomer})
                        await send(1,"configure",{**block,"version":saved["version"],"blocked":False})
                        renewed=await send(3,"form",{**tomorrow,"restaurant":"a"})
                        await send(3,"submit",{**tomorrow,"restaurant":"a","version":renewed["version"],"quantities":{item:"2"}})
                        summ=await send(1,"summary",tomorrow)
                        await send(1,"finalize",{**tomorrow,"revision":summ["revision"],"allow_incomplete":True})
                        ws=load_workbook(BytesIO(await send(1,"export",tomorrow,file=True)))["Заказ"]
                        assert [ws.cell(12,col).value for col in range(1,5)]==["00077","Новая упаковка","коробка",2]

                        # Exercise the new, deliberately narrow native entry point through PostgreSQL.
                        await pool.execute("""INSERT INTO users
                            (user_id,full_name,position,restaurant_key,is_super_admin,additional_restaurant_keys)
                            VALUES (10,'Мобильный УС','Управляющий сменой','a',false,ARRAY['b','d','office','closed']),
                            (11,'УС закреплённый','Управляющий сменой','c',false,ARRAY[]::text[]);""")

                        async def send_native(who, action, body, expected=200):
                            hdr={"Authorization":f"Bearer fixture-{who}"} if who is not None else {}
                            async with client.post("/api/wokker/native/v1/orders/"+action, json=body,headers=hdr) as res:
                                assert res.status==expected,(action,res.status,await res.text())
                                if expected!=404 or res.content_type=="application/json":
                                    assert res.headers["Cache-Control"]=="no-store"
                                    return (await res.json()).get("data")

                        await send_native(None,"setup",{},401)
                        await send_native(1,"setup",{},403)
                        await send_native(6,"setup",{},403)
                        await send_native(10,"mark_sent",{},404)
                        await send_native(10,"history",{"restaurant":"d"},400)
                        assert [i["key"] for i in (await send_native(10,"setup",{}))["restaurants"]]==["a","b"]
                        assert [i["key"] for i in (await send_native(11,"setup",{}))["restaurants"]]==["c"]
                        await send_native(10,"supplier_choices",{"restaurant":"d","date":p.today().isoformat()},403)
                        new_party=(await send(1,"configure",{"action":"create","name":"Native fixture only","items":catalog}))["id"]
                        order={"supplier":new_party,"date":p.today().isoformat(),"restaurant":"b"}
                        choice=await send_native(10,"supplier_choices",{"restaurant":"b","date":order["date"]})
                        assert any(item["id"]==new_party for item in choice["available"])
                        draft=await send_native(10,"form",order)
                        assert not draft["locked"] and draft["catalog"][0]["unit"]=="кг"
                        payload={**order,"version":draft["version"],"replacement_of":None,"quantities":{"RICE":"1,5"}}

                        async def native_race():
                            async with client.post("/api/wokker/native/v1/orders/submit",json=payload,
                                                   headers={"Authorization":"Bearer fixture-10"}) as res:
                                await res.read()
                                return res.status
                        assert sorted(await asyncio.gather(native_race(),native_race()))==[200,409]
                        assert not (await send(1,"summary",order))["sent"]
                        h=await send_native(10,"history",{})
                        match=next(i for i in h["orders"] if i["supplier"]==new_party)
                        assert match["restaurant"]=="b" and match["status"]=="submitted"
                        # a and b now share a batch; later, only b moves to another TU.
                        own = {**order, "restaurant":"a"}
                        own_form = await send_native(10,"form",own)
                        assert (await send_native(10,"submit",{**payload, **own, "version":own_form["version"]}))["submitted"]
                        rev=(await send(1,"summary",order))["revision"]
                        await send(1,"cancel_restaurant_order",{**order,"revision":rev})
                        assert (await send_native(10,"form",{**order,"batch":match["batch"]}))["cancelled"]
                        renewed=await send_native(10,"form",order)
                        assert not renewed["locked"] and renewed["replacement_of"]==match["batch"]
                        await send_native(10,"submit",payload,409)
                        assert (await send_native(10,"submit",{**payload,"replacement_of":match["batch"]}))["submitted"]
                        await pool.execute("UPDATE users SET position='HR' WHERE user_id=10")
                        await send_native(10,"history",{},403)
                        # Same queue protocol, two ordinary TUs, different assignments.
                        await pool.execute("UPDATE users SET is_super_admin=false WHERE user_id=1")
                        first = await send_native(1,"owner_queue",{})
                        second = await send_native(2,"owner_queue",{})
                        assert first["assigned"] and second["assigned"]
                        assert {i["received"] for i in first["orders"] if i["name"]=="Native fixture only"} == {1, 2}
                        assert all(i["name"]!="Native fixture only" for i in second["orders"])
                        await send_native(2,"owner_queue",{"territory_id":1},403)
                        await send_native(1,"submit",payload,403)
                        # b moves to TU 2; TU 1 still has a and c. Historical
                        # batches for b must not keep surfacing to TU 1.
                        await pool.execute("UPDATE restaurants SET territory_manager_id=2 WHERE key='b'")
                        for who in (1, 2):
                            queue = await send_native(who,"owner_queue",{})
                            assert queue["assigned"]
                            assert not [r for r in queue["orders"] if r["name"]=="Native fixture only"]
                        # No rewriting old batches, no change to the portal's history.
                        previous = await send(1,"territory_queue",{"status":"all"})
                        assert any(i["name"]=="Native fixture only" for i in previous["orders"])


        finally:
            await admin.execute(f"DROP SCHEMA {schema} CASCADE")
            await admin.close()
    asyncio.run(scenario())


def fixture_package():
    return {"version":1,"suppliers":[{
        "name":"Тестовый бланк","sheet":"Заказ","headers":["№","Номенклатура","Единица"],
        "header_row":6,"unit_column":3,"site_fields":{"name":3,"address":4,"window":5,"phone":6},
        "suffixes":["к","б"],"sites":[{"name":"Старое название","aliases":["А"],"phone":"OLD_PHONE"},
                                   {"name":"Б","aliases":[]}],
        "items":[{"sku":"same1","name":"Товар","unit":"кг","article":"007","row":7,
                  "hidden":False,"cells":["007","Товар","кг"]},
                 {"sku":"same2","name":"Товар 2","unit":"","article":"007","row":8,
                  "hidden":False,"cells":["007","Товар 2",""]},
                 {"sku":"same3","name":"Скрыть","unit":"кг","article":"","row":9,
                  "hidden":True,"cells":["","Скрыть","кг"]}],
    }]}


def test_supplier_layout_uses_current_directory_and_separate_units():
    name,catalog,layout=p.layouts.parse_package(fixture_package())[0]
    assert len(p.public_catalog(catalog)) == 2
    assert {i["article"] for i in catalog if i["sku"] in ("same1","same2")} == {"007"}
    assert p.quantities({"same1":"1 кор.","same2":"2б"},catalog)=={"same1":"1 к","same2":"2 б"}
    with pytest.raises(p.OrderError):
        p.quantities({"same2":"2"},catalog)
    with pytest.raises(p.OrderError):
        p.quantities({"same3":"1"},catalog)
    sample=[{"key":"r1","name":"А","quantities":{"same1":"1 к"}},
            {"key":"r2","name":"Б","quantities":{"same1":"2.5","same2":"1 б"}}]
    assert p.totals(sample)["same1"]=="2.5 + 1 к"
    official={"r1":{"name":"А (WOKKER)","address":"Новый адрес","window":"09:00–13:00",
                    "legal":"Тест ООО","phone":"NEW_PHONE"}}
    b=load_workbook(BytesIO(p.workbook(name,"2026-12-10",catalog,sample,layout,"2026-12-09",official)))
    s=b["Заказ"]
    assert s["A7"].value=="007" and s["A8"].value=="007"
    assert s["D3"].value=="А (WOKKER)" and s["E3"].value=="Б"
    assert s["D5"].value=="09:00–13:00" and s["D6"].value=="Кол-во"
    assert b["Данные ресторанов"]["E2"].value=="NEW_PHONE"
    assert s["D7"].value=="1к" and s["E7"].value==2.5 and s["E8"].value=="1б"
    assert s.row_dimensions[9].hidden
    assert b["Данные ресторанов"]["C2"].value=="Тест ООО"
    assert "OLD_PHONE" not in [c.value for row in s for c in row]
    layout["sites"][0]["restaurant_key"]="r2"
    assert [r["key"] for _,r,site in p.layouts.placements(sample,layout) if not site]==["r1"]


def test_supplier_contacts_visible_below_each_restaurant_in_main_excel():
    packet=fixture_package()
    data=packet["suppliers"][0]
    # Compact supplier blank with only the organization field under the name.
    data["site_fields"]={"name":3,"legal":4}
    name,catalog,layout=p.layouts.parse_package(packet)[0]
    orders=[{"key":"r1","name":"А","quantities":{"same1":"3"}},
            {"key":"r2","name":"Б","quantities":{"same1":"7"}},
            {"key":"no-order","name":"Нет заказа","quantities":{}}]
    routing={"r1":{"address":"Москва, длинный адрес с названием улицы, корпус 8",
                   "window":"09:00–13:00","phone":"+7 (000) 000-00-01","legal":"Тест ООО"},
             "r2":{"address":"Другой адрес","phone":"+7 (000) 000-00-02","legal":"Тест 2"},
             "no-order":{"address":"Не передавать поставщику"}}
    b=load_workbook(BytesIO(p.workbook(name,"2026-12-10",catalog,orders,layout,"2026-12-09",routing,
                                       header_contacts=True)))
    s=b["Заказ"]
    assert b.sheetnames==["Заказ"]
    assert [s[f"B{i}"].value for i in range(3,8)]==["Рестораны","Адрес","Время приёмки","Телефон","Номенклатура"]
    assert [s[f"D{i}"].value for i in range(3,8)]==["А",routing["r1"]["address"],"09:00–13:00","+7 (000) 000-00-01","Кол-во"]
    assert [s[f"E{i}"].value for i in range(3,8)]==["Б","Другой адрес","—","+7 (000) 000-00-02","Кол-во"]
    assert s["D6"].data_type=="s" and s["D4"].alignment.wrap_text
    assert s.row_dimensions[4].height>19 and not s.row_dimensions[4].hidden
    assert s["D8"].value==3 and s["E8"].value==7
    assert s.freeze_panes=="D8" and s.row_dimensions[10].hidden
    assert s.max_column==5
    book_values=[c.value for row in s for c in row]
    assert not any(v in book_values for v in ("Не передавать поставщику","Организация","Тест ООО"))


def test_receiving_window_validation():
    from routes.core import _receiving_window
    assert _receiving_window("09:00 - 13:15")=="09:00–13:15"
    assert _receiving_window("") is None
    for value in ("24:00–13:15","09:00–09:00","9:00–13:15",None):
        with pytest.raises(ValueError):
            _receiving_window(value)


def test_export_omits_remarks_without_shifting_the_wrong_values():
    packet=fixture_package()
    data=packet["suppliers"][0]
    data["headers"].insert(2,"Примечание")
    data["unit_column"]=4
    for row in data["items"]:
        row["cells"].insert(2,"не должно попасть в файл")
    name,catalog,layout=p.layouts.parse_package(packet)[0]
    order=[{"key":"r1","name":"А","quantities":{"same1":"3","same2":"1 к"}}]
    wb=load_workbook(BytesIO(p.workbook(name,"2026-12-10",catalog,order,layout,"2026-12-09")))
    s=wb["Заказ"]
    assert s["A1"].value=="WOKKER  /  Заказ поставщику «Тестовый бланк»"
    assert s["C6"].value=="Ед. изм." and s["D6"].value=="Кол-во"
    assert s["C7"].value=="кг" and s["D7"].value==3 and s["D7"].number_format=="General"
    assert s["D8"].value=="1к" and s["A7"].value=="007"
    assert s.column_dimensions["A"].width < s.column_dimensions["B"].width
    assert s.column_dimensions["C"].width < 11
    assert not any(c.value=="не должно попасть в файл" for row in s for c in row)

def test_single_price_column_and_fixed_precision_validation():
    from utils import procurement_layout as layout
    assert layout.price_column(None) is None
    assert layout.price_column({"headers":["Код","Товар","Единица","Цена"],"unit_column":3}) == 3
    assert layout.price_column({"headers":["Код","Товар","Единица","Цена за шт.","Цена за коробку"],"unit_column":3}) is None
    assert layout.price_text(" 4,6 ") == "4.60"
    assert layout.price_text("0") == "0.00"
    assert layout.price_text("") == ""
    for price in (-1, "-1", "1.001", "=1+2", "1e2", "1 000", "1000000000"):
        with pytest.raises(ValueError):
            layout.price_text(price)
