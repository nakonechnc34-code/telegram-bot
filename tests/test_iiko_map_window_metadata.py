"""Synthetic metadata-only checks: no map/credential exposure, provider or DB."""
import base64
import gzip
import json
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import patch

from utils import iiko_roster_network as network

KEY = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
ENABLED = "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED"
NOW = datetime(2026, 12, 24, 21, 0, tzinfo=timezone.utc)  # 25th Moscow
def uid(n):
    return f"00000000-0000-4000-8000-{n:012d}"


def config(start="2026-12-20", last="2026-12-25"):
    return {"version":1,"source":"iiko_cloud_attendance","valid_from":start,"valid_until":last,
            "restaurants":[{"restaurant_key":"alpha","organization_id":uid(1),
               "attendance_type_ids":[uid(2)],"employees":[{"wokker_user_id":41,"iiko_employee_id":uid(3)}]}]}


def env(doc):
    return {ENABLED:"1",KEY:json.dumps(doc)}


class MapWindowMetadataTests(TestCase):
    def metadata(self, doc=None, environment=None):
        with patch.object(network,"ClientSession",side_effect=AssertionError("network not allowed")), \
                patch.object(network,"NetworkPoint",side_effect=AssertionError("no point allowed")):
            return network.map_window_metadata(NOW,env(doc) if environment is None else environment)

    def test_inclusive_moscow_date_expired_and_future(self):
        for start,last,state in (("2026-12-20","2026-12-25","current"),
                                 ("2026-12-20","2026-12-24","expired"),
                                 ("2026-12-26","2026-12-31","not_yet_valid")):
            with self.subTest(state=state):
                doc=config(start,last)
                self.assertEqual(self.metadata(doc),{"valid_from":start,"valid_until":last,"state":state})
                # Missing credentials never yield a selectable point.
                self.assertIsNone(network.load_network_point("alpha",NOW,env(doc)))

    def test_moscow_midnight_closes_old_map_even_for_yesterday(self):
        values = env(config(last="2026-12-27"))
        for key in ("APP_ID", "CLIENT_SECRET", "API_KEY"):
            values[network._PREFIX + key] = "fixture"
        before = datetime(2026, 12, 27, 20, 59, 59, tzinfo=timezone.utc)
        after = datetime(2026, 12, 27, 21, tzinfo=timezone.utc)
        with patch.object(network, "ClientSession", side_effect=AssertionError("offline")):
            self.assertIsNotNone(network.load_network_point("alpha", before, values))
            self.assertEqual(network.map_window_metadata(after, values)["state"], "expired")
            for day in (before.date(), None):
                self.assertIsNone(network.load_network_point("alpha", after, values, attendance_date=day))

    def test_expired_or_future_map_still_refused_by_normal_reader(self):
        credentials={network._PREFIX+"APP_ID":"test-app",network._PREFIX+"CLIENT_SECRET":"test-secret",
                     network._PREFIX+"API_KEY":"test-key"}
        self.assertIsNotNone(network.load_network_point("alpha",NOW,env(config())|credentials))
        for doc in (config(last="2026-12-24"),config(start="2026-12-26",last="2026-12-31")):
            observed=[]
            self.assertIsNone(network.load_network_point("alpha",NOW,env(doc)|credentials,diagnostic=observed.append))
            self.assertEqual(observed,["map_window_invalid"])
            self.assertIsNone(network.load_network_point("alpha",NOW,env(doc)|credentials,_report_window=observed.append))

    def test_malformed_map_never_reveals_dates_even_when_expired(self):
        malformed=[]
        for doc in (config(start="2026-12-26",last="2026-12-24"),config(last="2027-12-24")):
            malformed.append(doc)
        m=config(last="2026-12-24")
        m["restaurants"].append(dict(m["restaurants"][0],restaurant_key="beta"))
        malformed.append(m)
        m=config(last="2026-12-24")
        m["restaurants"][0]["employees"][0]["iiko_employee_id"]="invalid"
        malformed.append(m)
        for doc in malformed:
            self.assertIsNone(self.metadata(doc))
        self.assertIsNone(self.metadata(environment=env(config())|{ENABLED:"0"}))
        self.assertIsNone(self.metadata(environment={ENABLED:"1"}))

    def test_exact_formats_preserve_same_safe_metadata(self):
        plain=env(config())
        wire=plain[KEY].encode()
        b64=base64.b64encode(wire).decode()
        zipped=base64.b64encode(gzip.compress(wire,mtime=0)).decode()
        base={ENABLED:"1"}
        expected=self.metadata(environment=plain)
        self.assertEqual(self.metadata(environment=base|{KEY+"_B64":b64}),expected)
        self.assertEqual(self.metadata(environment=base|{KEY+"_GZIP_B64":zipped}),expected)
        self.assertEqual(self.metadata(environment=base|{KEY+"_B64":b64,KEY+"_GZIP_B64":zipped}),expected)
        self.assertIsNone(self.metadata(environment=plain|{KEY+"_B64":b64}))
        self.assertIsNone(self.metadata(environment=base|{KEY+"_GZIP_B64":"!"}))
