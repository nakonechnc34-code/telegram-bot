from datetime import date
import asyncio
import unittest
from utils.native_roster_day import selected_day,selected_projection

DATE="2026-12-21"
def shift(name="A"): return {"employee":name,"position":"role","start":540,"end":700,"private_uid":42}
def fact(state="ready",**parts): return {"state":state,"version":1,"date":DATE,"restaurant_key":"r","mapped_only":True,**parts}
def week(shifts,attendance): return {"days":[{"date":"2026-12-20","shifts":[shift("unrelated")]},{"date":DATE,"shifts":shifts,"attendance":attendance}],"raw":"not-for-client"}

class NativeDayTest(unittest.TestCase):
    def test_role_change_keeps_neutral_v16_event_alongside_other_shifts(self):
        mark = {"name": "B", "position": "Кассир", "arrived_minute": 605}
        sample = fact(planned=[{"shift_index": 0, "arrived_minute": 480}],
                      unlinked=[dict(mark, raw_uid=55)])
        out = selected_projection(week([shift()], sample), "r", DATE)
        self.assertEqual(out["attendance"]["events"], [
            {"kind": "planned", "shift_indexes": [0], "arrived_minute": 480},
            {"kind": "actual_only", **mark},
        ])
        inconsistent = week([], fact("empty", unlinked=[mark]))
        self.assertEqual(selected_projection(inconsistent, "r", DATE)["attendance"], {"state": "unavailable"})
        with self.assertRaises(ValueError):
            selected_projection(week(None, fact(unlinked=[mark])), "r", DATE)

    def test_split_without_attaching_to_individual_shifts(self):
        data=week([shift(),shift()],fact(split_day=[{"shift_indexes":[0,1],"arrived_minute":550,"closed_minute":1200,"raw_uid":42}]))
        out=selected_projection(data,"r",DATE)
        self.assertEqual(out["attendance"]["events"],[{"kind":"split_day","shift_indexes":[0,1],"arrived_minute":550,"closed_minute":1200}])
        self.assertNotIn("private_uid",repr(out));self.assertNotIn("unrelated",repr(out));self.assertNotIn("raw_uid",repr(out))
        self.assertTrue(all("arrived_minute" not in s for s in out["shifts"]))
    def test_unpublished_positive_event_and_old_open(self):
        out=selected_projection(week(None,fact(actual_only=[{"name":"B","position":"X","arrived_minute":555}])),"r",DATE)
        self.assertIsNone(out["shifts"]);self.assertEqual(out["attendance"]["events"],[{"kind":"actual_only","name":"B","position":"X","arrived_minute":555}])
        self.assertNotIn("currently_at_work",repr(out));self.assertNotIn("no_show",repr(out))
    def test_unknown_not_empty(self):
        for f in (None,{"state":"ready"},fact("ready"),fact("unavailable"),dict(fact("empty"),mapped_only=False),dict(fact("empty"),date="2026-12-22")):
            self.assertEqual(selected_projection(week([],f),"r",DATE)["attendance"],{"state":"unavailable"})
        self.assertEqual(selected_projection(week([],fact("empty")),"r",DATE)["attendance"],{"state":"empty","mapped_only":True})
        self.assertEqual(selected_projection(week([],fact("waiting")),"r",DATE)["attendance"],{"state":"waiting"})
    def test_overlap_or_invalid_indexes_never_associated(self):
        for ids in ([0,0],[0,2],[True,1],[0]):
            with self.assertRaises(ValueError):
                selected_projection(week([shift(),shift()],fact(split_day=[{"shift_indexes":ids,"arrived_minute":560}])),"r",DATE)
        with self.assertRaises(ValueError):
            selected_projection(week([shift(),shift()],fact(planned=[{"shift_index":1,"arrived_minute":560}],split_day=[{"shift_indexes":[0,1],"arrived_minute":560}])),"r",DATE)
    def test_guard_and_revocation(self):
        body={"restaurant":"r","week":"current","attendance_date":DATE}
        async def run(owners,body=body,flags=(True,True)):
            owners,flags=iter(owners),iter(flags);reads=[]
            async def owner(): return next(owners)
            async def read(uid,k,w,d):
                reads.append((uid,k,w,d));return week([shift()],fact("empty"))
            def parse(d,w):
                if d!=DATE:raise ValueError()
                return date.fromisoformat(d)
            out=await selected_day(body,enabled=lambda:next(flags),owner_now=owner,checked_date=parse,read_scoped=read)
            return out,reads
        for owners in ([False], [True], [None]):
            self.assertEqual(asyncio.run(run(owners)),((403,None),[]))
        for bad in (dict(body,week="next"),dict(body,attendance_date="2027-01-01"),dict(body,login="any")):
            self.assertEqual(asyncio.run(run([123],bad)),((400,None),[]))
        self.assertEqual(asyncio.run(run([],flags=[False])),((404,None),[]))
        for owners in ([123,None],[123,456],[123,True]):
            self.assertEqual(asyncio.run(run(owners))[0],(403,None))
        self.assertEqual(asyncio.run(run([123,123],flags=[True,False]))[0],(403,None))
        self.assertEqual(asyncio.run(run([123,123]))[0][0],200)
