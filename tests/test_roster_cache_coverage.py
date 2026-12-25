"""Coverage statuses: synthetic only, never connect to iiko or production."""
from datetime import datetime, timedelta, timezone
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch, AsyncMock, MagicMock
from routes import roster_cache_coverage as coverage


class HeaderTests(TestCase):
    def setUp(self):
        self.now=datetime(2026,12,22,10,tzinfo=timezone.utc)
        self.head={"observed_at":self.now,"expires_at":self.now+timedelta(minutes=15),
                   "covered_count":3,"allowed_count":3,"facts_valid":True,
                   "verified_empty":False,"fact_count":2,"ticket":7,"source_counts":[7,4,3]}

    def classify(self, minutes=0, **modify):
        return coverage._classify(dict(self.head,**modify), self.now+timedelta(minutes=minutes))

    def test_exact_metrics_not_estimated(self):
        r=self.classify()
        self.assertEqual((r["state"], r["upstream_rows"],r["upstream_distinct"],r["projected"]),
                         ("fresh_positive",4,3,2))
        self.assertEqual((r["reconciliation"],r["projection_gap"]),("partial",1))
        complete=self.classify(fact_count=3)
        self.assertEqual((complete["reconciliation"],complete["projection_gap"]),("reconciled",0))

    def test_no_header_is_unknown(self):
        r=self.classify(observed_at=None)
        self.assertEqual(r["state"],"no_snapshot")
        self.assertIsNone(r["upstream_rows"]);self.assertIsNone(r["projected"])

    def test_unmeasured_distinct_from_confirmed_zero(self):
        r=self.classify(fact_count=0,verified_empty=True,source_counts=[7,0,0])
        self.assertEqual((r["state"],r["upstream_rows"],r["projected"]),("fresh_empty",0,0))
        r=self.classify(fact_count=0,verified_empty=True,source_counts=[7,1,1])
        self.assertEqual((r["state"],r["upstream_distinct"],r["projected"]),("unmeasured",1,None))
        self.assertEqual((r["reconciliation"],r["projection_gap"]),("partial",1))
        self.assertEqual(self.classify(fact_count=0,verified_empty=True,source_counts=[7,0,1])["state"],"unmeasured")

    def test_never_borrow_old_metrics_or_invalid_counts(self):
        for raw in ([4,4,3],[7,2,1],[7,2,4],[True,1,1],None,[7,401,3]):
            with self.subTest(raw=raw):
                res=self.classify(source_counts=raw)
                self.assertEqual(res["projected"],2)
                self.assertIsNone(res["upstream_rows"])
                self.assertEqual(res["reconciliation"],"unmeasured")
                self.assertIsNone(res["projection_gap"])

    def test_retention_positive_and_empty(self):
        self.assertEqual(self.classify(4.99)["state"],"fresh_positive")
        pos=self.classify(5)
        self.assertEqual((pos["state"],pos["projected"]),("stale_positive",2))
        self.assertEqual((pos["upstream_rows"],pos["upstream_distinct"]),(4,3))
        self.assertEqual(pos["observed_at"],self.now.isoformat(timespec="seconds"))
        zero=self.classify(5,verified_empty=True,fact_count=0,source_counts=[7,0,0])
        self.assertEqual(zero["state"],"stale_empty_unusable");self.assertIsNone(zero["projected"])
        self.assertEqual((zero["upstream_rows"],zero["upstream_distinct"]),(0,0))
        for raw in ([4,4,3], [7,2,1], None):
            stale=self.classify(5,source_counts=raw)
            self.assertEqual(stale["projected"],2)
            self.assertIsNone(stale["upstream_rows"]);self.assertIsNone(stale["upstream_distinct"])
        expired=self.classify(15)
        self.assertEqual(expired["state"],"expired")
        self.assertIsNone(expired["projected"]);self.assertIsNone(expired["upstream_rows"])

    def test_changed_moscow_observation_day(self):
        self.now=datetime(2026,12,22,20,59,tzinfo=timezone.utc)
        r=self.classify(2,observed_at=self.now,expires_at=self.now+timedelta(minutes=15))
        self.assertEqual(r["state"],"expired");self.assertIsNone(r["upstream_rows"])

    def test_bad_rows_do_not_publish_counts(self):
        for bad in ({"facts_valid":False},{"covered_count":1},{"verified_empty":True},{"fact_count":4}):
            with self.subTest(bad=bad):
                r=self.classify(**bad)
                self.assertEqual(r["state"],"unmeasured");self.assertIsNone(r["projected"])


class AuthorizationTests(IsolatedAsyncioTestCase):
    async def test_unprivileged_never_measured(self):
        with patch.object(coverage,"_run",AsyncMock(side_effect=AssertionError)):
            self.assertIsNone(await coverage.report({"is_super_admin":False},"session"))

    async def test_revocation_or_flags_do_not_leak(self):
        permission=[True,False]
        async def run(fn,*args):
            if fn is coverage._measure:
                return {"state":"measured","mapping_window":{"valid_from":"2026-12-20","valid_until":"2026-12-25","state":"current"}}
            return permission.pop(0)
        with patch.object(coverage,"_run",side_effect=run), patch.object(coverage,"_settings",return_value=()):
            self.assertIsNone(await coverage.report({"is_super_admin":True},"session"))
        permission=[True,True]
        with patch.object(coverage,"_run",side_effect=run), patch.object(coverage,"_settings",side_effect=[(1,),(2,)]):
            self.assertEqual(await coverage.report({"is_super_admin":True},"session"),{"state":"unavailable"})


class MappingBasisTests(TestCase):
    def test_base_only_marker_is_opt_in(self):
        self.assertEqual(coverage._mapping_basis({}), {})
        self.assertEqual(coverage._mapping_basis({coverage._LINK_READ_FLAG:'0'}), {})
        self.assertEqual(coverage._mapping_basis({coverage._LINK_READ_FLAG:'1'}), {'mapping_basis':'base_only'})


class MapReadOnlyCoverageTests(TestCase):
    def test_map_only_does_not_open_database_when_coverage_disabled(self):
        metadata={"valid_from":"2026-12-20","valid_until":"2026-12-25","state":"current"}
        with patch.object(coverage,"_not_before",0), patch.object(coverage,"map_window_metadata",return_value=metadata), \
                patch.object(coverage,"get_conn",side_effect=AssertionError("no database for metadata")):
            res=coverage._measure(({},None,False,False))
        self.assertEqual(res,{"state":"unavailable","mapping_window":metadata})

    def test_point_reason_categories_allowlist(self):
        for reason,expected in (("map_missing","map_missing"),("map_window_invalid","map_window_invalid"),
                                ("point_unmapped","point_unmapped"),("credentials_invalid","credentials_invalid"),
                                ("map_conflict_raw_b64","map_conflict"),("map_schema_invalid","map_invalid"),
                                ("map_value_type_invalid_raw","map_invalid"),("arbitrary_value","unknown")):
            self.assertEqual(coverage._map_reason(["map_blank_raw",reason]),expected)
        self.assertEqual(coverage._map_reason([]),"unknown")

    def test_expired_map_point_reason_does_not_invent_zero(self):
        now=datetime(2026,12,25,10,tzinfo=timezone.utc)
        def rejected(*args,diagnostic,**kwargs):
            diagnostic("map_window_invalid")
            return None
        with patch.object(coverage,"load_network_point",side_effect=rejected), \
                patch.object(coverage,"eligible_points",return_value={}):
            result=coverage._day_report(None,[("alpha","Точка",True)],now.date(),now,({},None,False,True),coverage.time.monotonic())
        point=result["points"][0]
        self.assertEqual(point["state"],"mapping_unavailable")
        self.assertEqual(point["mapping_reason"],"map_window_invalid")
        self.assertIsNone(point["eligible"]);self.assertIsNone(point["projected"])


class ActiveGateInventoryTests(TestCase):
    def test_inactive_and_empty_gate_excluded_without_names(self):
        rows=[{"point_key":"alpha","name":"Active A"},
              {"point_key":"closed","name":None},
              {"point_key":"orphan","name":None},
              {"point_key":"beta","name":"Active B"},
              {"point_key":None,"name":None}]
        entries,excluded=coverage._active_gate_entries(rows)
        self.assertEqual(entries,[("alpha","Active A",True),("beta","Active B",True)])
        self.assertEqual(excluded,2)
        self.assertEqual(coverage._active_gate_entries([rows[-1]]),([],0))

    def test_measure_reports_active_count_and_excludes_inactive_gate_names(self):
        now=datetime(2026,12,25,12,tzinfo=timezone.utc)
        env=dict.fromkeys(coverage._FLAGS,"1")
        env["WOKKER_IIKO_ROSTER_OPERATION_SCOPE"]="00000000-0000-4000-8000-000000000001"
        settings=(env,now.date(),False,True)
        db=MagicMock()
        cur=db.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[{"point_key":"alpha","name":"Active A","measured_at":now},
                                    {"point_key":"closed_secret_key","name":None,"measured_at":now}]
        wanted=[]
        def missing(key,*args,diagnostic,**kwargs):
            wanted.append(key)
            diagnostic("point_unmapped")
            return None
        with patch.object(coverage,"_not_before",0), patch.object(coverage,"get_conn",return_value=db), \
                patch.object(coverage,"_settings",return_value=settings), \
                patch.object(coverage.roster,"enabled",return_value=True), patch.object(coverage,"_at",return_value=now), \
                patch.object(coverage,"map_window_metadata",return_value=None), \
                patch.object(coverage,"load_network_point",side_effect=missing), \
                patch.object(coverage,"eligible_points",return_value={}):
            result=coverage._measure(settings)
        self.assertEqual(result["state"],"measured")
        self.assertEqual((result["gate_points"],result["excluded_inactive_points"]),(1,1))
        self.assertEqual(wanted,["alpha","alpha"])
        for day in result["days"]:
            self.assertEqual(len(day["points"]),1)
            self.assertEqual(day["points"][0]["restaurant"],"Active A")
            self.assertEqual(day["points"][0]["state"],"unmapped_restaurant")
        self.assertNotIn("closed_secret_key",repr(result))
