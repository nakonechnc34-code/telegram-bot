import asyncio
import unittest
from utils.iiko_roster_sync_core import Core, ScopeKey, Snapshot, Limited, Budget


def keys(count):
    return [ScopeKey('schedule', f'point-{i}', '2026-12-22', 'mapping-v1') for i in range(count)]


class CoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_warm_network_budget_and_fast_cache_read(self):
        clock = [0]; calls=[]; k=keys(15)
        async def fetch(key):
            calls.append((clock[0],key)); return Snapshot(('synthetic',), True)
        core=Core(lambda:clock[0],fetch,k)
        for i in range(15):
            clock[0]=i*30
            self.assertTrue(await core.step(selected=k[-1]))
            self.assertFalse(await core.step())
        self.assertEqual(len(set(key for _,key in calls)),15)
        self.assertEqual([t for t,_ in calls], list(range(0,421,30)))
        self.assertEqual(core.read(k[-1],lambda _:True)[0],'stale')
        self.assertEqual(core.read(k[0],lambda _:False),('unavailable',None,None))
        self.assertEqual(core.read(k[0],lambda _:1),('unavailable',None,None))
        self.assertEqual(len(calls),15)
        clock[0]=450
        self.assertTrue(await core.step(selected=k[-1]))
        self.assertEqual(core.read(k[-1],lambda _:True),('fresh',('synthetic',),0))

    async def test_partial_and_error_do_not_replace_complete_snapshot(self):
        clock=[0]; k=keys(1); mode=['ok']
        async def fetch(key):
            if mode[0]=='limited': raise Limited(90)
            if mode[0]=='error': raise OSError('synthetic error')
            return Snapshot(('synthetic' if mode[0]=='ok' else 'partial',),mode[0]=='ok')
        core=Core(lambda:clock[0],fetch,k)
        await core.step(); clock[0]=300; mode[0]='partial'; await core.step()
        self.assertEqual(core.read(k[0],lambda _:True),('stale',('synthetic',),300))
        clock[0]=600; mode[0]='error'; await core.step()
        self.assertEqual(core.read(k[0],lambda _:True),('stale',('synthetic',),600))
        clock[0]=900; self.assertEqual(core.read(k[0],lambda _:True),('unavailable',None,None))
        mode[0]='limited'; await core.step(); clock[0]=989
        self.assertFalse(await core.step()); self.assertGreaterEqual(core.global_due,990)

    async def test_dedup_and_cancel(self):
        clock=[0]; k=keys(2); started=asyncio.Event(); release=asyncio.Event(); calls=[]
        async def fetch(key):
            calls.append(key); started.set(); await release.wait(); return Snapshot((),True)
        core=Core(lambda:clock[0],fetch,k)
        run=asyncio.create_task(core.step(selected=k[1])); await started.wait()
        clock[0]=100; self.assertFalse(await core.step(k[0])); self.assertEqual(calls,[k[1]])
        await core.close(); self.assertTrue(await run)
        self.assertEqual(core.read(k[1],lambda _:True),('unavailable',None,None))
        self.assertFalse(await core.step())

    async def test_unknown_scope_denied_and_empty_distinguished(self):
        clock=[0]; k=keys(1)
        async def fetch(key): return Snapshot((),True)
        core=Core(lambda:clock[0],fetch,k)
        self.assertEqual(core.read(k[0],lambda _:True),('unavailable',None,None))
        await core.step()
        self.assertEqual(core.read(k[0],lambda _:True),('fresh',(),0))
        unknown=ScopeKey('sales','point-0','2026-12-22','mapping-v1')
        self.assertEqual(core.read(unknown,lambda _:True),('unavailable',None,None))
        def bad(_): raise RuntimeError('authorization failed')
        self.assertEqual(core.read(k[0],bad),('unavailable',None,None))

    async def test_shared_provider_budget_is_respected_between_domains(self):
        clock=[0]; schedule=keys(1)[0]; sales=ScopeKey('sales','point-0','2026-12-22','mapping-v1')
        budget=Budget(); seen=[]; started=asyncio.Event(); release=asyncio.Event()
        async def fetch(k):
            seen.append(k)
            if k==schedule:
                started.set(); await release.wait()
                raise Limited(90)
            return Snapshot((),True)
        a=Core(lambda:clock[0],fetch,[schedule],budget=budget)
        b=Core(lambda:clock[0],fetch,[sales],budget=budget)
        read=asyncio.create_task(a.step()); await started.wait()
        clock[0]=50; self.assertFalse(await b.step())
        release.set(); await read
        clock[0]=139; self.assertFalse(await b.step())
        clock[0]=140; self.assertTrue(await b.step())
        self.assertEqual(seen,[schedule,sales]); self.assertEqual(b.read(sales,lambda _:True)[0],'fresh')

if __name__=='__main__': unittest.main()
