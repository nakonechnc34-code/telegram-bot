"""Fence provenance contract; no actual Docker, VPS, database or provider."""
from datetime import datetime,timezone,timedelta
import unittest
import core_held_fence_materializer as f

class Cases(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc)
        self.owner=(self.now-timedelta(minutes=2)).isoformat()
        self.stop=(self.now+timedelta(hours=2)).isoformat()
        self.quiet=(self.now-timedelta(hours=3)).isoformat()
        self.config=dict(legacy_sha="a"*40,quiet_since=self.quiet)
        self.cut=dict(legacy_deploy_sha="a"*40,quiet_since=self.quiet)
    def build(self,owner=None,stop=None,phrase=None,docker=True,ref="owner-message-ref"):
        return f.build(self.config,self.cut,"a"*64,"b"*64,"c"*64,owner or self.owner,stop or self.stop,
                       ref,phrase or f.PHRASE,self.now,docker)
    def test_exact_fence_and_bounded_provenance(self):
        actual,fence=self.build()
        self.assertEqual(fence["evidence_sha256"],f.sha(f.encode(actual)))
        self.assertFalse(actual["current_amvera_dashboard_independently_verified"])
        self.assertTrue(actual["historical_amvera_stop_git_disconnect_reviewed"])
        self.assertTrue(actual["fresh_vps_docker_empty"])
        self.assertFalse(actual["activation_allowed"])
        self.assertTrue(actual["unknown_external_callers_not_ruled_out"])
        self.assertEqual(actual["provider_calls"],0)
        self.assertEqual(set(fence),{"version","action","checked_at","quiet_since","fence_until","legacy_deploy_sha","evidence_sha256",
          "owner_attests_same_logical_company","owner_attests_same_new_triplet_as_diagnostics","all_known_callers_fenced","known_inflight_zero",
          "integration_disconnected","no_new_provider_call","no_activation","independent_fence_reviewed"})
    def test_stale_short_future_and_nonempty_fail(self):
        for args in (dict(owner=(self.now-timedelta(minutes=16)).isoformat()),
          dict(owner=(self.now+timedelta(minutes=1)).isoformat()),
          dict(stop=(self.now+timedelta(minutes=2)).isoformat()),dict(stop=(self.now+timedelta(hours=25)).isoformat()),
          dict(phrase="NOT_APPROVED"),dict(docker=False),dict(ref="bad ref")):
            with self.assertRaises(ValueError):self.build(**args)
        self.cut["legacy_deploy_sha"]="f"*40
        with self.assertRaises(ValueError):self.build()
