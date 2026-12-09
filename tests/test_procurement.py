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

    async def scenario():
        dsn = os.environ["PROCUREMENT_TEST_DSN"]
        schema = "procurement_" + uuid4().hex
        admin = await asyncpg.connect(dsn)
        await admin.execute(f"CREATE SCHEMA {schema}")
        try:
            async with asyncpg.create_pool(dsn,min_size=1,max_size=5,server_settings={"search_path":schema}) as pool:
                root = Path(__file__).resolve().parents[1]
                for _ in range(2):
                    for name in ("000_create_core_tables.sql","054_supplier_orders.sql"):
                        await pool.execute((root/"database"/name).read_text())
                await pool.execute("""INSERT INTO users (user_id,full_name,position,restaurant_key,is_super_admin)
                    VALUES (1,'ТУ 1','Территориальный управляющий','a',true),
                    (2,'ТУ 2','Территориальный управляющий','d',false),
                    (3,'УС А','Управляющий рестораном','a',false),
                    (4,'УС Б','Управляющий','b',false),
                    (5,'УС Д','Управляющий ресторана','d',false),
                    (6,'Повседневное HR','HR','a',false),
                    (7,'УС закрыт','Управляющий','closed',false),
                    (8,'УС В','Управляющий','c',false);
                    INSERT INTO restaurants (key,name,territory_manager_id,force_status)
                    VALUES ('a','А',1,null),('b','Б',1,null),('c','В',1,null),('d','Д',2,null),
                    ('office','Офис',1,null),('closed','Закрыт',1,'temporarily_closed');
                """)
                app = web.Application()
                app.add_routes(p.routes)
                async def actor(req):
                    return {"user_id":int(req.headers["Authorization"].split()[-1])}, None
                with patch.object(p,"get_auth_user",actor), patch.object(p.db,"get_pool",return_value=pool):
                    async with TestClient(TestServer(app)) as client:
                        async def send(who, action, body, status=200, file=False):
                            headers={"Authorization":f"Bearer {who}"} if who is not None else {}
                            async with client.post("/api/orders/"+action,json=body,headers=headers) as res:
                                assert res.status == status, (action,res.status,await res.text() if res.status!=status else "")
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
                        assert summary["orders"][2]["quantities"] == {}
                        await send(1,"export",base,409)
                        await send(1,"finalize",{**base,"revision":summary["revision"]})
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
        finally:
            await admin.execute(f"DROP SCHEMA {schema} CASCADE")
            await admin.close()
    asyncio.run(scenario())
