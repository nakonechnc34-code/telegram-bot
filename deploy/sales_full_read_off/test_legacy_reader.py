import os,asyncio,json,hashlib,unittest,uuid,tempfile
from datetime import datetime,timedelta
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo
import asyncpg
from legacy_reader import Reader,Boundary,native_scope,ROLE,SCHEMA
from aiohttp import web
MSK=ZoneInfo("Europe/Moscow")
SOCKET=os.environ.get("SALES_FULL_FIXTURE_SOCKET","/mnt/wokker-db-secure/socket")
SOURCE=Path(os.environ["SALES_FULL_FIXTURE_SOURCE"])
NOW=datetime.now(MSK).date();DAY=NOW-timedelta(days=3);PRIOR=DAY-timedelta(days=7)
@asynccontextmanager
async def connect(role):
    c=await asyncpg.connect(host=SOCKET,port=55432,user=role,database="postgres",timeout=3)
    try:yield c
    finally:await c.close()
@asynccontextmanager
async def factory():
    async with connect(ROLE) as c:yield c
def owner():return dict(user_id=1,login="own01",full_name="Owner",position="Руководитель проекта",is_admin=True,is_super_admin=True,is_blocked=False,is_fired=False,permissions={})
def tu():return dict(user_id=2,login="ter02",full_name="TU",position="Территориальный управляющий",is_admin=True,is_super_admin=False,is_blocked=False,is_fired=False,permissions={"sales_access":True})
ROWS=[dict(key="a",name="A",active=True,territory_manager_id=2),dict(key="b",name="B",active=True,territory_manager_id=3),dict(key="c",name="Closed C",active=False,territory_manager_id=2),dict(key="office",name="Офис",active=True,territory_manager_id=2)]
def body(r):return json.loads(r.body)
class FullReader(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.reader=Reader(SOURCE,factory,Boundary(DAY,"a"*64),view_digest=os.environ.get("SALES_FULL_VIEW_DIGEST"))
        self.own=native_scope(owner(),ROWS);self.tu=native_scope(tu(),ROWS)
    async def call(self,op,b=None,scope=None,status=200):
        r=await self.reader.read(op,b or {},scope or self.tu)
        self.assertEqual(r.status,status,(op,body(r)))
        return body(r)
    async def test_old_full_dashboard_mobile_plans_and_historical_scope(self):
        cur=await self.call("restaurants",{"directory_only":True});self.assertEqual({x["key"] for x in cur["data"]},{"a"})
        f={"date_from":DAY.isoformat(),"date_to":DAY.isoformat()}
        hist=await self.call("restaurants",dict(directory_only=True,**f));self.assertEqual({x["key"] for x in hist["data"]},{"a","c"})
        d=await self.call("dashboard",dict(period="custom",channel="all",restaurant_key="a",**f))
        self.assertEqual(d["data"]["overview"]["total_sales"],150)
        self.assertEqual({x["key"] for x in d["data"]["by_restaurant"]},{"a"})
        self.assertTrue(all(x["can_delete"] is False for x in d["data"]["imports"]))
        m=await self.call("mobile-overview",dict(period="custom",channel="all",restaurant_keys=["a"],mobile_summary=True,**f))
        self.assertEqual(m["turnover"],150)
        pl=await self.call("plans",dict(channel="all",restaurant_key="a",**f))
        self.assertFalse(pl["data"]["can_edit"]);self.assertEqual(pl["data"]["restaurants"][0]["plan"],200);self.assertEqual(pl["data"]["restaurants"][0]["actual"],150)
        await self.call("plans",dict(action="save",channel="all",restaurant_key="a",**f),status=403)
        await self.call("dashboard",dict(period="custom",restaurant_key="b",**f),status=403)
        await self.call("dashboard",{"period":"1d"},status=503)
        self.assertEqual((await self.call("home-preview",status=503))["error"],"CURRENT_OR_UNCERTIFIED_METRICS_HELD")
    async def test_old_reports_records_privacy_rating_and_permissions(self):
        f={"date_from":DAY.isoformat(),"date_to":DAY.isoformat()}
        report=await self.call("restaurant-turnover",f);self.assertEqual({x["key"] for x in report["data"]},{"a","c"})
        point=next(x for x in report["data"] if x["key"]=="a");self.assertEqual(point["turnover"]["total"],150)
        order=await self.call("order-type-report",f);point=next(x for x in order["data"] if x["key"]=="a");self.assertEqual(point["metrics"]["total"]["checks"],3)
        cmp=await self.call("hourly-comparison",{"current":DAY.isoformat(),"previous":PRIOR.isoformat(),"cutoff":24})
        self.assertEqual({x["key"] for x in cmp["data"]},{"a","c"})
        avg=await self.call("hourly-average",{"restaurant_key":"a"});self.assertEqual(avg["restaurant_key"],"a")
        records=await self.call("records",dict(restaurant_key="a",page=1,limit=50,**f));self.assertEqual(records["data"]["total"],2)
        self.assertNotIn("Guest Secret",str(records));self.assertNotIn("Other Point",str(records))
        mapping=await self.call("order-type-settings",dict(action="get",**f));self.assertFalse(mapping["data"]["can_edit"])
        await self.call("order-type-settings",{"action":"save"},status=403)
        rating=await self.call("rating",dict(category="starters",restaurant_keys=["a"],**f))
        self.assertEqual([x["key"] for x in rating["rows"]],["a"]);self.assertEqual(rating["rows"][0]["quantity"],7)
        me=await self.call("me");self.assertFalse(me["can_check_iiko"]);self.assertFalse(me["can_enter_sales_turnover"])
        with self.assertRaises(RuntimeError):native_scope(dict(tu(),permissions={}),ROWS)
        # Today's uncertified saved rows are never returned as live.
        await self.call("products",{"period":"30d"},status=503)
    async def test_unix_worker_reuses_exact_reader_scope_and_denies_wrong_key(self):
        await self.reader.verify_startup()
        from native_gateway import Worker,Client,ROUTES
        self.assertNotIn(("POST","/api/sales/import"),ROUTES)
        self.assertNotIn(("POST","/api/sales/login"),ROUTES)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"sales.sock";key=b"k"*32;uid=os.getuid()
            server=await asyncio.start_unix_server(Worker(self.reader,key,uid).handle,path=str(path))
            try:
                c=Client(path,key,uid)
                f={"period":"custom","date_from":DAY.isoformat(),"date_to":DAY.isoformat(),"restaurant_key":"a","channel":"all"}
                status,result=await c.call("dashboard",f,self.tu)
                self.assertEqual(status,200);self.assertEqual(result["data"]["overview"]["total_sales"],150)
                status,_=await c.call("dashboard",dict(f,restaurant_key="b"),self.tu);self.assertEqual(status,403)
                status,_=await c.call("dashboard",{"period":"1d"},self.own);self.assertEqual(status,503)
                with self.assertRaises((RuntimeError,asyncio.IncompleteReadError)):await Client(path,b"w"*32,uid).call("dashboard",f,self.tu)
                with self.assertRaises(RuntimeError):await Client(path,key,uid+1).call("dashboard",f,self.tu)
            finally:server.close();await server.wait_closed()
    async def test_db_role_has_no_raw_source_or_other_scope_and_no_write(self):
        async with connect(ROLE) as c:
            self.assertEqual(await c.fetchval("SELECT count(*) FROM sales_full_read.sales_records"),0)
            async with c.transaction(readonly=True):
                await c.fetchval("SELECT set_config('wokker_sales_read.keys',$1,true)",'["a"]')
                await c.fetchval("SELECT set_config('wokker_sales_read.cutoff',$1,true)",DAY.isoformat())
                self.assertEqual({r["restaurant_key"] for r in await c.fetch("SELECT restaurant_key FROM sales_full_read.sales_records")},{"a"})
                self.assertEqual(await c.fetchval("SELECT count(*) FROM sales_full_read.sales_records WHERE sale_date=$1",NOW),0)
            with self.assertRaises(asyncpg.InsufficientPrivilegeError):await c.fetch("SELECT password_hash FROM public.users")
            with self.assertRaises(asyncpg.InsufficientPrivilegeError):await c.fetch("SELECT api_key FROM public.restaurant_integrations")
            with self.assertRaises((asyncpg.InsufficientPrivilegeError,asyncpg.ReadOnlySQLTransactionError)):await c.execute("UPDATE sales_full_read.sales_daily_plans SET amount=999")
async def seed():
    async with connect("postgres") as c:
        await c.execute("INSERT INTO public.users VALUES (1,'Owner','Руководитель проекта','own01','never'),(2,'TU A','Территориальный управляющий','ter02','never'),(3,'TU B','Территориальный управляющий','ter03','never'),(9,'Guest Secret','тайный гость','gst09','never')")
        await c.execute("INSERT INTO public.control_guest_identity_history VALUES(9,'Guest Secret','gst09')")
        await c.execute("INSERT INTO public.restaurants VALUES ('a','A','A address',1,'open',2),('b','Other Point','B address',2,'open',3),('c','Closed C','C',3,'closed',2),('office','Офис','O',4,'open',2)")
        await c.execute("INSERT INTO public.restaurant_integrations VALUES('a','A','1','never','never'),('b','B','2','never','never')")
        mapping={"cash":"Зал","delivery":"Доставка"}
        await c.execute("INSERT INTO public.sales_order_type_settings VALUES(1,$1::jsonb,$2::jsonb)",json.dumps(mapping,ensure_ascii=False),json.dumps(["cash"]))
        for i,k in enumerate(("a","b","c","office"),1):
            await c.execute("INSERT INTO public.sales_imports VALUES($1,$2,$3::date::timestamp,$3::date::timestamp,2,'completed','fixture.xlsx','none',$4,'never')",i,k,DAY,9 if k=="a" else 1)
        vals=[("a",DAY,"cash",100,2,"Guest Secret",1),("a",DAY,"delivery",50,1,"Ordinary",1),("b",DAY,"cash",1000,10,"Other",2),("c",DAY,"cash",70,1,"Ordinary",3),("office",DAY,"cash",9999,1,"Office",4),("a",PRIOR,"cash",40,1,"Ordinary",1),("a",NOW,"cash",7777,1,"Uncertified",1)]
        for id,(k,d,payment,amount,checks,employee,imp) in enumerate(vals,1):
            extra=json.dumps({"opening_hour":12,"check_count":checks,"reported_discount":10,"source_restaurant":"Fixture"})
            await c.execute("INSERT INTO public.sales_records VALUES($1,$2,$3,'Category','Sub','Product','SKU',$4,10,$5,20,30,30,$6,'1',10,$7,$8::jsonb,$9)",id,k,d,checks,amount,payment,employee,extra,imp)
        await c.execute("INSERT INTO public.sales_daily_summary VALUES('a',$1,150,40,60,40,3,3,50,100,0,50,1)",DAY)
        await c.execute("INSERT INTO public.sales_daily_plans VALUES('a',$1,200,1,now()),('b',$1,999,1,now())",DAY)
        await c.execute("INSERT INTO public.sales_hall_daily_plans VALUES('a',$1,100,1,now())",DAY)
        uid="11111111-1111-1111-1111-111111111111"
        await c.execute("INSERT INTO public.sales_rating_product_settings VALUES('starters',ARRAY[$1::uuid])",uuid.UUID(uid))
        await c.execute("INSERT INTO public.sales_rating_goal_versions VALUES($1,9,10,11,12)",PRIOR)
        fingerprint=hashlib.sha256(json.dumps(["cash-rating-v1","A","1",mapping,{"starters":[uid]}],sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()
        await c.execute("INSERT INTO public.sales_rating_daily_facts VALUES('a',$1,$2,$3::jsonb,now(),now())",DAY,fingerprint,json.dumps({"starters":7}))
if __name__=="__main__":
    asyncio.run(seed());unittest.main()
