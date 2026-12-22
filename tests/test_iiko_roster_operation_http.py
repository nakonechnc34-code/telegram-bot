import asyncio
from datetime import datetime,timezone
import unittest
from multidict import CIMultiDict
from utils.iiko_roster_pilot import RosterLimited,_json_post,_TOKEN_PATH,_ATTENDANCE_PATH
from utils.iiko_roster_sync_budget import backoff

class OperationHttpTest(unittest.TestCase):
    def test_429_before_body(self):
        class Response:
            status=429;headers=CIMultiDict({"Retry-After":"120"})
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            @property
            def content(self): raise AssertionError("body read")
        class Fake:
            def post(self,*args,**kwargs):return Response()
        for path in (_TOKEN_PATH,_ATTENDANCE_PATH):
            with self.subTest(path=path):
                with self.assertRaises(RosterLimited) as result:
                    asyncio.run(_json_post(Fake(),path,{}))
                self.assertEqual(backoff(result.exception.retry_after),(False,120))

    def test_header_policy(self):
        for value,expected in [(None,(False,60)),("nonsense",(False,60)),("999999999",(True,0)),("Mon, 21 Dec 2026 10:02:00 GMT",(False,120))]:
            with self.subTest(value=value):
                self.assertEqual(backoff(RosterLimited(value,datetime(2026,12,21,10,tzinfo=timezone.utc)).retry_after),expected)
