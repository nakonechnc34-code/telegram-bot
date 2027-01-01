import unittest
from datetime import datetime,timezone,timedelta
from current_source import IndexedSource,roster_digest
from test_current_source import make,indexed
from current_revenue_asof_off import projection
class AsOf(unittest.TestCase):
    def test_latest_unknown_never_coalesced_but_explicit_last_known(self):
        now=datetime.now(timezone.utc);old=make(at=now-timedelta(seconds=60));new=make(at=now,unknown=True,multi=True)
        sources={s.generation:s for s in (old,new)};index=indexed([old,new]);view=IndexedSource(index,new,sources.__getitem__)
        result=projection(view,("a",),{"a":"Native A"},roster_digest(new.names),now)
        for day in result["days"]:
            self.assertIsNone(day["turnover"]);self.assertEqual(day["unknown"],1)
            p=day["points"][0];self.assertIsNone(p["turnover"]);self.assertEqual(p["name"],"Native A")
            if day["day"] in old.dates:self.assertEqual(p["last_known"]["turnover"],"150.00")
        self.assertFalse(result["last_known_used_in_total"])
        with self.assertRaises(RuntimeError):projection(view,("a","b"),{"a":"A"},roster_digest(new.names),now)
    def test_present_and_unknown_no_network_total(self):
        now=datetime.now(timezone.utc);s=make(at=now)
        result=projection(s,("a","b"),{"a":"Native A","b":"Native B"},roster_digest(s.names),now)
        self.assertTrue(all(d["turnover"] is None and d["present"]==1 and d["unknown"]==1 for d in result["days"]))
        self.assertTrue(all(d["points"][0]["turnover"]=="150.00" and d["points"][1]["turnover"] is None for d in result["days"]))
if __name__=="__main__":unittest.main()
