import asyncio,json,unittest
from datetime import date,datetime,timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,Mock,patch
from routes import schedule_iiko_network as net

class WarmTests(unittest.IsolatedAsyncioTestCase):
    async def test_off_does_not_read_or_start(self):
        with patch.object(net,'_warm_enabled',return_value=False),patch.object(net,'_optional',AsyncMock(side_effect=AssertionError)),patch.object(net,'load_network_point',side_effect=AssertionError):
            self.assertFalse(await net.warm_point('alpha'))
            self.assertEqual(await net._warm_tick('beta'),'beta')
            ctx=net.roster_warm_context(None);await ctx.__anext__();await ctx.aclose()
    async def scenario(self,old='unavailable',state='ready',change=None):
        now=datetime(2026,12,22,10,tzinfo=timezone.utc)
        point=NS(date=now.date(),valid_through=now.date(),employees=((1,'linked'),),organization_id='org',attendance_types=('work',))
        fetched=[];published=[];projection=NS(user_id=1,arrived_at=now,closed_at=None)
        async def db(fn,*args,**kw):
            if fn is net.store.read:return NS(state=old) if old is not None else None
            self.assertIs(fn,net.store.publish);published.append((args,kw));return True
        async def snapshot(p,ids,clock,scope,receipt,worker):
            self.assertTrue(worker);self.assertEqual(ids,(1,));fetched.append(p);receipt['ticket']=(1,now)
            return NS(state=lambda clock:state,rows=() if state=="empty" else ({"employeeId":"linked"},{"employeeId":"linked"}),fetched_at=now)
        async def eligible(fn,p):return () if change=='ids' and fetched else (1,)
        def current(*a, **kwargs):return None if fetched and change=='map' else point
        with patch.object(net,'_warm_enabled',return_value=True),patch.object(net,'_now',return_value=now),patch.object(net,'load_network_point',side_effect=current),patch.object(net,'_run',side_effect=eligible),patch.object(net.store,'scope_from_point',return_value=object()),patch.object(net,'_optional',side_effect=db),patch.object(net,'_snapshot',side_effect=snapshot),patch.object(net,'confirmed_arrivals',return_value=() if state in ('empty','unmatched') else (projection,)):
            ok=await net.warm_point('alpha')
        return ok,len(fetched),published
    async def test_cold_and_stale_refresh(self):
        for old in ('unavailable','stale'):
            ok,calls,rows=await self.scenario(old);self.assertTrue(ok);self.assertEqual(calls,1);self.assertFalse(rows[0][1]['verified_empty'])
            self.assertEqual(rows[0][1]['source_counts'], (2,1))
    async def test_fresh_skips_and_missing_db_fails_closed(self):
        for s in ('ready','empty',None):
            self.assertEqual(await self.scenario(s),(False,0,[]))
    async def test_lost_scope_drops_response(self):
        for change in ('ids','map'):
            self.assertEqual(await self.scenario(change=change),(False,1,[]))
    async def test_verified_empty_only(self):
        ok,n,rows=await self.scenario(state='empty');self.assertTrue(ok);self.assertTrue(rows[0][1]['verified_empty'])
        self.assertEqual(rows[0][1]['source_counts'], (0,0))
        self.assertEqual(await self.scenario(state='unavailable'),(False,1,[]))
    async def test_admin_flags_do_not_guess_network_freshness_or_start_warmup(self):
        scope="00000000-0000-4000-8000-000000000001"
        env={"WOKKER_IIKO_ROSTER_OPERATION_SCOPE":scope,
             "WOKKER_IIKO_ROSTER_SHARED_FRESH_ENABLED":"1","WOKKER_IIKO_ROSTER_OPERATION_GATE_ENABLED":"1",
             "WOKKER_IIKO_ACCOUNT_HOLD_ENABLED":"1","WOKKER_IIKO_ROSTER_WARMUP_ENABLED":"0"}
        async def db(f, fn, group):
            self.assertIs(f,net._store_call);self.assertIs(fn,net.opbudget.point_count)
            self.assertEqual(str(group),scope);return 15
        with patch.dict(net.os.environ,env,clear=True),patch.object(net,"_run",side_effect=db),patch.object(net,"_snapshot",side_effect=AssertionError):
            self.assertEqual(await net.core_counts(),{
                "shared":True,"gate":True,"hold":True,"warm":False,"allowed_points":15,"fresh_points":None})
        with patch.dict(net.os.environ,{},clear=True),patch.object(net,"_run",side_effect=AssertionError):
            self.assertIsNone((await net.core_counts())["allowed_points"])

    async def test_round_robin_one_point_per_tick(self):
        keys=('a','b','c');calls=[]
        async def db(fn,*args):return keys if fn is net.opbudget.warm_keys else 0
        async def once(key):calls.append(key)
        with patch.dict(net.os.environ,{'WOKKER_IIKO_ROSTER_OPERATION_SCOPE':'00000000-0000-4000-8000-000000000001','WOKKER_IIKO_ACCOUNT_HOLD_SCOPE':'00000000-0000-4000-8000-000000000002'}),patch.object(net,'_warm_enabled',return_value=True),patch.object(net,'_optional',side_effect=db),patch.object(net,'warm_point',side_effect=once):
            last=''
            for _ in range(4):last=await net._warm_tick(last)
        self.assertEqual(calls,['a','b','c','a'])

    async def test_blocked_tick_keeps_cursor_and_does_not_read_eligibility(self):
        group = '00000000-0000-4000-8000-000000000001'
        account = '00000000-0000-4000-8000-000000000002'
        env = {'WOKKER_IIKO_ROSTER_OPERATION_SCOPE':group, 'WOKKER_IIKO_ACCOUNT_HOLD_SCOPE':account}
        due_lists = iter([(), ('b', 'c'), (), ('a', 'c')])
        async def db(fn, *args):
            if fn is net.opbudget.warm_keys:
                self.assertEqual(tuple(map(str,args)), (group,account))
                return next(due_lists)
            self.assertIs(fn,net.store.prune)
        once = AsyncMock()
        with patch.dict(net.os.environ,env,clear=True),patch.object(net,'_warm_enabled',return_value=True),patch.object(net,'_optional',side_effect=db),patch.object(net,'warm_point',once):
            cursor = 'a'
            result = []
            for _ in range(4):
                cursor = await net._warm_tick(cursor)
                result.append(cursor)
            self.assertEqual(result, ['a','b','b','c'])
            self.assertEqual([x.args[0] for x in once.await_args_list], ['b','c'])

    async def test_invalid_map_explains_skip_before_provider_or_db(self):
        def invalid(key, clock, *, diagnostic):
            diagnostic("map_window_invalid")
            return None
        with patch.object(net,"_warm_enabled",return_value=True),patch.object(net,"load_network_point",side_effect=invalid),patch.object(net,"note_network_diagnostic") as notes,patch.object(net,"_run",AsyncMock(side_effect=AssertionError)),patch.object(net,"_snapshot",AsyncMock(side_effect=AssertionError)):
            self.assertFalse(await net.warm_point("synthetic-secret-point"))
            self.assertEqual([x.args for x in notes.call_args_list],[("map_window_invalid",),("warmup_point_unavailable_map_window",),("warmup_point_unavailable",)])

    async def test_no_eligible_worker_and_unavailable_cache_are_distinct(self):
        now=datetime(2026,12,22,10,tzinfo=timezone.utc)
        point=NS(date=now.date(),valid_through=now.date())
        for ids, expected in (((), "warmup_no_eligible"), ((1,), "warmup_cache_unavailable")):
            with patch.object(net,"_warm_enabled",return_value=True),patch.object(net,"_now",return_value=now),patch.object(net,"load_network_point",return_value=point),patch.object(net,"_run",AsyncMock(return_value=ids)),patch.object(net.store,"scope_from_point",return_value=object()),patch.object(net,"_optional",AsyncMock(return_value=None)),patch.object(net,"_snapshot",AsyncMock(side_effect=AssertionError)),patch.object(net,"note_network_diagnostic") as notes:
                self.assertFalse(await net.warm_point("synthetic-secret-point"))
                notes.assert_called_once_with(expected)

    async def test_worklist_db_failure_is_not_ordinary_cooldown(self):
        env={"WOKKER_IIKO_ROSTER_OPERATION_SCOPE":"00000000-0000-4000-8000-000000000001","WOKKER_IIKO_ACCOUNT_HOLD_SCOPE":"00000000-0000-4000-8000-000000000002"}
        for keys, expected in ((None,"warmup_worklist_unavailable"), ((),"warmup_no_due")):
            with patch.dict(net.os.environ,env,clear=True),patch.object(net,"_warm_enabled",return_value=True),patch.object(net,"_optional",AsyncMock(side_effect=[keys,0])),patch.object(net,"warm_point",AsyncMock(side_effect=AssertionError)),patch.object(net,"note_network_diagnostic") as notes:
                self.assertEqual(await net._warm_tick("synthetic-secret-point"),"synthetic-secret-point")
                notes.assert_called_once_with(expected)

    async def test_fixed_diagnostics_are_throttled_and_no_arbitrary_value_is_logged(self):
        with patch.object(net,"_last_diagnostic",{}),patch.object(net.time,"monotonic",side_effect=[1.0,2.0,302.0,303.0]),patch.object(net,"_log") as log:
            net.note_network_diagnostic("synthetic-secret-point")
            net.note_network_diagnostic("warmup_point_unavailable")
            net.note_network_diagnostic("warmup_point_unavailable")
            net.note_network_diagnostic("warmup_point_unavailable")
            net.note_network_diagnostic("warmup_no_due")
            self.assertEqual([x.args for x in log.warning.call_args_list],[("iiko_roster_diagnostic reason=%s","warmup_point_unavailable")]*2)
            log.info.assert_called_once_with("iiko_roster_diagnostic reason=%s","warmup_no_due")

    async def test_real_loader_failure_is_correlated_even_when_specific_log_already_throttled(self):
        # Pure map parser; no network, scope claim, DB or real credentials.
        from utils import iiko_roster_network as network
        now=datetime(2026,12,28,10,tzinfo=timezone.utc)
        valid={"version":1,"source":"iiko_cloud_attendance","valid_from":"2026-12-20","valid_until":"2026-12-31","restaurants":[{"restaurant_key":"alpha","organization_id":"00000000-0000-4000-8000-000000000001","attendance_type_ids":["00000000-0000-4000-8000-000000000002"],"employees":[{"wokker_user_id":41,"iiko_employee_id":"00000000-0000-4000-8000-000000000003"}]}]}
        env={"WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"1"}
        key="WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"
        cases=[
            ({}, "alpha", "map_missing", "map_missing"),
            ({key:json.dumps({**valid,"valid_until":"2026-12-27"})}, "alpha", "map_window_invalid", "map_window"),
            ({key:json.dumps(valid)}, "beta", "point_unmapped", "unmapped"),
            ({key:json.dumps(valid)}, "alpha", "credentials_invalid", "credentials"),
            ({key:"not-json"}, "alpha", "map_schema_invalid", "map_invalid"),
        ]
        for additional, point_key, loader_reason, suffix in cases:
            with self.subTest(suffix=suffix),patch.dict(net.os.environ,env|additional,clear=True),patch.object(net,"_warm_enabled",return_value=True),patch.object(net,"_now",return_value=now),patch.object(network,"ClientSession",side_effect=AssertionError("network forbidden")),patch.object(net,"_run",AsyncMock(side_effect=AssertionError)),patch.object(net,"_snapshot",AsyncMock(side_effect=AssertionError)),patch.object(net,"_last_diagnostic",{loader_reason:10}),patch.object(net.time,"monotonic",return_value=11),patch.object(net,"_log") as log:
                self.assertFalse(await net.warm_point(point_key))
                self.assertEqual([x.args for x in log.warning.call_args_list],[("iiko_roster_diagnostic reason=%s","warmup_point_unavailable_"+suffix),("iiko_roster_diagnostic reason=%s","warmup_point_unavailable")])

    async def test_point_unavailable_does_not_log_untrusted_or_guess_reason(self):
        now=datetime(2026,12,28,10,tzinfo=timezone.utc)
        def unknown(key, clock, *, diagnostic):
            diagnostic("synthetic-secret-point")
            return None
        for result, reason in ((unknown,"unknown"),
                               (lambda *a,**kw:NS(date=now.date(),valid_through=None),"validity_missing"),
                               (lambda *a,**kw:NS(date=date(2026,12,27),valid_through=now.date()),"date_changed")):
            with self.subTest(reason=reason),patch.object(net,"_warm_enabled",return_value=True),patch.object(net,"_now",return_value=now),patch.object(net,"load_network_point",side_effect=result),patch.object(net,"note_network_diagnostic") as notes,patch.object(net,"_run",AsyncMock(side_effect=AssertionError)),patch.object(net,"_snapshot",AsyncMock(side_effect=AssertionError)):
                self.assertFalse(await net.warm_point("synthetic-secret-point"))
                self.assertEqual([x.args for x in notes.call_args_list],[("warmup_point_unavailable_"+reason,),("warmup_point_unavailable",)])
