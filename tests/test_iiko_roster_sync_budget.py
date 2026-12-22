import unittest
from utils.iiko_roster_sync_budget import budget_read, backoff, Limited

class BudgetAdapter(unittest.IsolatedAsyncioTestCase):
    async def test_no_provider_without_current_lease(self):
        clock=[0]; calls=[]; granted=[False]; latency=[0]; finished=[True]
        async def claim(scope,owner):
            calls.append(('claim',scope,owner));clock[0]+=latency[0];return granted[0]
        async def finish(scope,hold,seconds,owner):
            calls.append(('finish',scope,owner,hold,seconds));return finished[0]
        async def provider():calls.append(('http',));return ('synthetic',)
        args=dict(claim=claim,finish=finish,provider=provider,now=lambda:clock[0])
        self.assertEqual(await budget_read('opaque',**args),('disabled',None));self.assertFalse(calls)
        self.assertEqual(await budget_read('opaque',enabled=True,**args),('waiting',None));self.assertEqual(len(calls),1)
        granted[0]=True;latency[0]=10
        self.assertEqual(await budget_read('opaque',enabled=True,**args),('waiting',None));self.assertEqual(len(calls),2)
        latency[0]=0;finished[0]=False
        self.assertEqual(await budget_read('opaque',enabled=True,**args),('unavailable',None))
        self.assertEqual(calls[-3][2],calls[-1][2])
        finished[0]=True
        self.assertEqual(await budget_read('opaque',enabled=True,**args),('ready',('synthetic',)))

    async def test_provider_failure_preserves_lease_and_429_sets_backoff(self):
        calls=[]
        async def claim(*a):return True
        async def finish(*a):calls.append(a);return True
        async def timed_out():raise TimeoutError()
        async def limited():raise Limited(90)
        args=dict(enabled=True,claim=claim,finish=finish)
        self.assertEqual(await budget_read('opaque',provider=timed_out,**args),('unavailable',None))
        self.assertFalse(calls)
        self.assertEqual(await budget_read('opaque',provider=limited,**args),('limited',None))
        self.assertEqual(calls[0][:3],('opaque',False,90))
        self.assertEqual(backoff(None),(False,60))
        self.assertEqual(backoff(86401),(True,0))

if __name__=='__main__':unittest.main()
