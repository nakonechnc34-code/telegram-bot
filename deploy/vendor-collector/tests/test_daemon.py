from datetime import datetime,timezone,timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from daemon import cycle,url,setup_deadline
from supervisor import nginx_config,origin
from utils.vendor_observation_client import TransportError

NOW=datetime(2026,12,24,20,59,tzinfo=timezone.utc)

class DaemonTests(unittest.TestCase):
    def test_calendar_and_setup_expiry(self):
        self.assertIn("from=2026-12-23",url(NOW))
        self.assertIn("to=2026-12-24",url(NOW))
        self.assertIn("to=2026-12-25",url(NOW+timedelta(minutes=1)))
        self.assertEqual(setup_deadline((NOW+timedelta(minutes=10)).isoformat(),NOW),NOW+timedelta(minutes=10))
        for t in (NOW, NOW+timedelta(minutes=21)):
            with self.assertRaises(ValueError):setup_deadline(t.isoformat(),NOW)
    def test_public_desktop_closed_by_default_and_authenticated_in_setup(self):
        directory=Path("/run/synthetic")
        off=nginx_config(directory)
        self.assertIn("location / { return 404; }",off)
        self.assertNotIn("websockify",off)
        setup=nginx_config(directory,True,"https://collector.example.test")
        self.assertEqual(setup.count("auth_basic_user_file"),2)
        self.assertIn("127.0.0.1:6080",setup)
        self.assertIn('$http_origin != "https://collector.example.test"',setup)
        self.assertIn('proxy_set_header Authorization ""',setup)
        for value in ("http://collector.example.test","https://foo.test/anything","https://foo.test;return 200"):
            with self.assertRaises(ValueError):origin(value)
    def test_dispatch_only_current_candidate_and_no_retry_on_uncertain(self):
        page=object();mapping={"a":"А","b":"Б"}
        snapshot={"visible_total":2}
        read=Mock(return_value=snapshot)
        candidate={"state":"ready","observation_id":"synthetic"}
        body={"comment":"Синтетический комментарий"}
        comment=Mock(return_value=body)
        client=Mock()
        client.post.side_effect=[{"visible":2,"queued":1},candidate,{"state":"sent"},{"state":"empty"}]
        self.assertEqual(cycle(page,mapping,client,True,read=read,comment_read=comment),{"visible":2,"queued":1,"sent":1})
        comment.assert_called_once_with(page,mapping,snapshot,candidate)
        self.assertEqual([x.args[0] for x in client.post.call_args_list],["snapshot","next","dispatch","next"])
        client.reset_mock();client.post.side_effect=[{"visible":2,"queued":1},candidate,{"state":"unconfirmed"}]
        with self.assertRaises(TransportError):cycle(page,mapping,client,True,read=read,comment_read=comment)
        self.assertEqual(client.post.call_count,3)
        client.reset_mock();client.post.side_effect=[{"visible":2,"queued":1}]
        self.assertEqual(cycle(page,mapping,client,False,read=read,comment_read=comment)["sent"],0)
        self.assertEqual(client.post.call_count,1)
if __name__=="__main__":unittest.main()
