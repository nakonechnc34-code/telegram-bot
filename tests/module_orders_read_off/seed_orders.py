"""Exact #944 synthetic ACL, migrations and fixture roles; no real source."""
import asyncpg
import json
from pathlib import Path
from orders_contract import provision,verify_acl

ROLES={
    "owner":(987101,"Администратор",True,True),"tu":(987102,"Территориальный управляющий",False,False),
    "foreign_tu":(987103,"Территориальный управляющий",False,False),
    "us":(987104,"Управляющий сменой",False,False),"foreign_us":(987105,"Управляющий сменой",False,False),
    "hr":(987106,"HR",True,False),"rp":(987107,"Руководитель проекта",True,False),
    "guest":(987108,"Тайный гость",False,False),
}
def secret(name):
    s=(Path("/keys")/name).read_text().strip()
    assert len(s)==64 and all(c in "0123456789abcdef" for c in s)
    return s
async def connect(database,user="fixture_admin",password=None):
    return await asyncpg.connect(host="/var/run/postgresql",database=database,user=user,password=password or secret("admin"))

async def main():
    from routes import procurement
    admin=await connect("sales_history_auth_fixture")
    try:
        assert await admin.fetchval("SELECT current_database()")=="sales_history_auth_fixture"
        assert await admin.fetchval("SELECT current_user")=="fixture_admin"
        await admin.execute("CREATE DATABASE orders_reader_ci")
        await admin.execute("REVOKE ALL ON DATABASE orders_reader_ci FROM PUBLIC")
        for role,(uid,position,flag,owner) in ROLES.items():
            await admin.execute("""INSERT INTO users(user_id,login,position,is_admin,is_super_admin,is_fired,permissions,password_hash)
                SELECT $1,$2,$3,$4,$5,false,'{}'::jsonb,password_hash FROM users WHERE user_id=99""",
                uid,f"ord{uid%100:02}",position,flag,owner)
        assert not await admin.fetchval("SELECT has_database_privilege('pilot_auth','orders_reader_ci','CONNECT')")
    finally:await admin.close()
    conn=await connect("orders_reader_ci")
    try:
        await conn.execute("""
            CREATE TABLE users(user_id bigint PRIMARY KEY,full_name text,login text,position text,
                is_admin bool,is_super_admin bool,is_fired bool DEFAULT false,restaurant_key text,
                additional_restaurant_keys text[] DEFAULT '{}',private_field text);
            CREATE TABLE restaurants(key text PRIMARY KEY,name text,territory_manager_id bigint,force_status text,sort integer DEFAULT 0);
        """)
        for p in sorted(Path("/lab/orders-db").glob("*.sql")):await conn.execute(p.read_text())
        a,a2,missing,b,closed=("orders-ci-a","orders-ci-extra","orders-ci-missing","orders-ci-b","orders-ci-closed")
        day=procurement.today()
        catalog=json.dumps([{"sku":"RICE","name":"Рис","unit":"кг"},{"sku":"OIL","name":"Масло","unit":"л"}])
        async with conn.transaction():
            for role,(uid,position,flag,owner) in ROLES.items():
                await conn.execute("""INSERT INTO users(user_id,full_name,login,position,is_admin,is_super_admin,private_field)
                    VALUES($1,$2,$3,$4,$5,$6,'PRIVATE_FIXTURE')""",uid,"CI "+role,"orders-ci-"+role,position,flag,owner)
            for point,territory in ((a,"tu"),(a2,"tu"),(missing,"tu"),(b,"foreign_tu"),(closed,"tu")):
                await conn.execute("""INSERT INTO restaurants(key,name,territory_manager_id,force_status) VALUES($1,$1,$2,$3)""",
                    point,ROLES[territory][0],"temporarily_closed" if point==closed else "open")
            await conn.execute("""UPDATE users SET restaurant_key=$1,additional_restaurant_keys=$2::text[]
                    WHERE user_id=$3""",a,[a2,b,closed],ROLES["us"][0])
            await conn.execute("UPDATE users SET restaurant_key=$1 WHERE user_id=$2",b,ROLES["foreign_us"][0])
            sid=await conn.fetchval("INSERT INTO procurement_suppliers(name,items) VALUES('CI supplier',$1::jsonb) RETURNING id",catalog)
            await conn.execute("INSERT INTO procurement_item_blocks(supplier_id,sku,changed_by) VALUES($1,'OIL',$2)",sid,ROLES["owner"][0])
            batches={}
            for actor in ("tu","foreign_tu"):
                batches[actor]=await conn.fetchval("""INSERT INTO procurement_batches(territory_id,supplier_id,delivery_date,catalog)
                    VALUES($1,$2,$3,$4::jsonb) RETURNING id""",ROLES[actor][0],sid,day,catalog)
            assert sid==1 and batches=={"tu":1,"foreign_tu":2}
            for point,actor,manager,amount in ((a,"tu","us","2"),(a2,"tu","us","3"),(b,"foreign_tu","foreign_us","9")):
                await conn.execute("""INSERT INTO procurement_orders(batch_id,supplier_id,delivery_date,restaurant_key,
                    restaurant_name,submitted_by,original) VALUES($1,$2,$3,$4,$4,$5,$6::jsonb)""",
                    batches[actor],sid,day,point,ROLES[manager][0],json.dumps({"RICE":amount}))
            await conn.execute("""INSERT INTO procurement_adjustments(batch_id,restaurant_key,revision,quantities,note,actor_id)
                VALUES($1,$2,1,'{"RICE":"4"}','CI correction',$3)""",batches["tu"],a2,ROLES["tu"][0])
            await conn.execute("UPDATE procurement_batches SET revision=1 WHERE id=$1",batches["tu"])
        await provision(conn,secret("orders"))
        reader=await connect("orders_reader_ci","orders_ci_reader",secret("orders"))
        try:
            await verify_acl(reader,ROLES["guest"][0])
            for role in ("pilot_auth","control_ci_reader","tabell_ci_reader"):
                assert not await conn.fetchval("SELECT has_database_privilege($1,'orders_reader_ci','CONNECT')",role)
            for db in ("sales_history_auth_fixture","control_reader_ci","tabell_reader_ci"):
                assert not await conn.fetchval("SELECT has_database_privilege('orders_ci_reader',$1,'CONNECT')",db)
        finally:await reader.close()
    finally:await conn.close()
