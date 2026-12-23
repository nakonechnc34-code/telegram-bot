"""Historical mapping guard: no real provider or personnel data in these tests."""
from datetime import date
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch, AsyncMock
from routes import roster_link_history_guard as history, schedule_iiko_pilot as pilot

DAY=date(2026,12,22)
TODAY=date(2026,12,23)
OWNER={"user_id":9,"is_super_admin":True}
ALIAS={"user_id":1,"is_super_admin":False}


def plan():
    return {"today":TODAY.isoformat(),"days":[{"date":DAY.isoformat(),"shifts":[]}]}


def base_positive():
    p=plan()
    p["days"][0]["attendance"]={"state":"ready","planned":[{"shift_index":0,"arrived_minute":500}]}
    return p


class GuardTests(IsolatedAsyncioTestCase):
    async def test_flag_off_and_alias_never_resolve(self):
        with patch.object(history.roster,"_today",return_value=TODAY), patch.object(history,"_run",AsyncMock()) as run:
            with patch.dict(history.os.environ,{history.FLAG:"0"}):
                self.assertIsNone(await history.guard(OWNER,"key","alpha",DAY))
            with patch.dict(history.os.environ,{history.FLAG:"1"}):
                self.assertIsNone(await history.guard(ALIAS,"key","alpha",DAY))
                self.assertIsNone(await history.guard(OWNER,"key","alpha",TODAY))
                self.assertIsNone(await history.guard(OWNER,"key","alpha",None))
            run.assert_not_called()


    async def test_effective_history_avoids_legacy_and_discards_changed_authority(self):
        async def db_call(fn,*args):
            if fn is pilot.schedule_roster.week:
                return plan()
            return True

        for stages,legacy,unmeasured in [
            ([("unavailable",None)],0,True),
            ([("denied",None)],0,False),
            ([("base","v1"),("unavailable",None)],1,True),
            ([("base","v1"),("base","v2")],1,True),
            ([("base","v1"),("base","v1")],1,False),
            ([None,None],1,False),
        ]:
            with self.subTest(stages=stages), patch.dict(pilot.os.environ,{"WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"1"}), \
                 patch.object(pilot,"_run",side_effect=db_call), \
                 patch.object(history,"guard",AsyncMock(side_effect=stages)), \
                 patch.object(pilot,"_annotate_current_week",AsyncMock(side_effect=lambda *a,**kw:base_positive())) as read:
                data=await pilot.annotate_current_week(OWNER,"key","alpha",plan(),attendance_date=DAY,which="current")
                self.assertEqual(read.await_count,legacy)
                fact=data["days"][0].get("attendance")
                if unmeasured:
                    self.assertEqual(fact,{"version":1,"date":DAY.isoformat(),"restaurant_key":"alpha","state":"history_unmeasured"})
                elif legacy:
                    self.assertEqual(fact["state"],"ready")
                else:
                    self.assertIsNone(fact)

    async def test_alias_retains_legacy_base_no_resolver(self):
        async def db_call(fn,*args):
            return True
        with patch.dict(pilot.os.environ,{"WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"1",history.FLAG:"1"}), \
             patch.object(pilot,"_run",side_effect=db_call), \
             patch.object(history.roster,"_today",return_value=TODAY), \
             patch.object(history,"_run",AsyncMock()) as guard_db, \
             patch.object(pilot,"_annotate_current_week",AsyncMock(side_effect=lambda *a,**kw:base_positive())) as read:
            data=await pilot.annotate_current_week(ALIAS,"key","alpha",plan(),attendance_date=DAY)
            self.assertEqual(data["days"][0]["attendance"]["state"],"ready")
            guard_db.assert_not_called()
            self.assertEqual(read.await_count,1)
