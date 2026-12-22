import asyncio,unittest,urllib.error,os
from email.message import Message
from uuid import uuid4
from unittest.mock import patch
from multidict import CIMultiDict
from scripts import check_iiko_sales_access as sales
from utils import iiko_account_hold as hold
from utils.iiko_roster_pilot import RosterLimited,_json_post,_TOKEN_PATH,_ATTENDANCE_PATH

class CrossTransportTest(unittest.TestCase):
    def scenario(self,first,dbwrite,duplicates=False,broken=False):
        scope=uuid4()
        state={'hold':0,'calls':0,'limit':False}
        def tx(fn,group,*args):
            self.assertEqual(scope,group)
            if broken: raise hold.CoordinationUnavailable('unavailable')
            if fn is hold.pending:return state['hold']
            self.assertIs(fn,hold.record)
            if not dbwrite:raise hold.CoordinationUnavailable('no write')
            state['hold']=hold.backoff(args[0])[1]
        class OK:
            headers=Message();headers['Content-Type']='application/json'
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,n):return b'{}'
        class Opener:
            def open(self,request,timeout):
                state['calls']+=1
                if state['limit']:
                    h=Message();h['Retry-After']='120'
                    if duplicates:h['Retry-After']='999999'
                    raise urllib.error.HTTPError(request.full_url,429,'',h,None)
                return OK()
        class Content:
            async def iter_chunked(self,n):yield b'{}'
        class Response:
            content_type='application/json';content=Content()
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
        class Session:
            def post(self,*args,**kwargs):
                state['calls']+=1;r=Response();r.status=429 if state['limit'] else 200;r.headers=CIMultiDict({'Retry-After':'120'})
                if duplicates:r.headers.add('Retry-After','999999')
                return r
        def S():return sales.iiko_request(Opener(),0,{})
        def R():return asyncio.run(_json_post(Session(),_ATTENDANCE_PATH,{}))
        with patch.dict(os.environ,{'WOKKER_IIKO_ACCOUNT_HOLD_ENABLED':'1','WOKKER_IIKO_ACCOUNT_HOLD_SCOPE':str(scope)}),patch.object(hold,'transaction',tx):
            if broken:
                for fn in (S,R):
                    with self.assertRaises((sales.ProbeError,hold.CoordinationUnavailable)):fn()
                self.assertEqual(state['calls'],0);return
            self.assertEqual(S(),{});self.assertEqual(R(),{})
            state['limit']=True
            for fn in ((S,R) if first=='sales' else (R,S)):
                with self.assertRaises((sales.ProbeHTTPError,RosterLimited)):fn()
            self.assertEqual(state['calls'],3)
            self.assertEqual(state['hold'],(60 if duplicates else 120) if dbwrite else 0)
    def test_sales_then_roster(self):self.scenario('sales',True)
    def test_roster_then_sales(self):self.scenario('roster',True)
    def test_sales_failed_write(self):self.scenario('sales',False)
    def test_roster_failed_write(self):self.scenario('roster',False)
    def test_duplicate_sales(self):self.scenario('sales',True,True)
    def test_duplicate_roster(self):self.scenario('roster',True,True)
    def test_failed_admission(self):self.scenario('sales',False,broken=True)
    def test_no_scope(self):
        with patch.dict(os.environ,{'WOKKER_IIKO_ACCOUNT_HOLD_ENABLED':'0'}),patch.object(hold,'transaction',side_effect=AssertionError):
            self.assertIsNone(hold.configured())
        with patch.dict(os.environ,{'WOKKER_IIKO_ACCOUNT_HOLD_ENABLED':'1','WOKKER_IIKO_ACCOUNT_HOLD_SCOPE':''}):
            with self.assertRaises(hold.CoordinationUnavailable):asyncio.run(_json_post(object(),_TOKEN_PATH,{}))
            with self.assertRaises(sales.ProbeError):sales.iiko_request(object(),0,{})
