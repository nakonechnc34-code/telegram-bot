"""Disposable PostgreSQL checks for retained historical attendance cache/budget tables.
Live iiko PWA source scenarios are retired; current authenticated plan-only
routes are covered by test_team_schedule_roster_pg.py.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo
from psycopg2 import sql
from utils import iiko_roster_sync_budget as budget
from utils import iiko_roster_sync_store as store
import base64
import gzip
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg2
import pytest


@pytest.fixture
def connections():
    dsn=os.getenv('WOKKER_IIKO_BRIDGE_TEST_DSN')
    if not dsn:pytest.skip('requires disposable PostgreSQL')
    url=urlsplit(dsn)
    assert url.scheme=='postgresql' and url.hostname=='127.0.0.1' and url.path=='/wokker_iiko_bridge_test'
    schema='sync_core_test_'+uuid4().hex
    first=psycopg2.connect(dsn); second=psycopg2.connect(dsn)
    try:
        with first,first.cursor() as cur:
            cur.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
            cur.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
            cur.execute(Path('database/iiko_sync_core.sql').read_text(encoding='utf-8'))
        with second,second.cursor() as cur:
            cur.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(schema)))
        yield first,second
    finally:
        first.rollback(); second.rollback(); second.close()
        with first,first.cursor() as cur:
            cur.execute(sql.SQL('DROP SCHEMA IF EXISTS {} CASCADE').format(sql.Identifier(schema)))
        first.close()


def issue(conn):
    with conn,conn.cursor() as cur:return store.issue_ticket(cur)


def read(conn,scope,now):
    with conn,conn.cursor() as cur:return store.read(cur,scope,now)


def test_guarded_generation_fresh_stale_empty_and_pruning(connections):
    a,b=connections
    t1,o1=issue(a);t2,o2=issue(b)
    day=o2.astimezone(ZoneInfo('Europe/Moscow')).date()
    scope=store.Scope('synthetic',day,'a'*64,(1,2))
    ends=o2+timedelta(minutes=30)
    f1=store.Fact(1,o1 if o1.astimezone(ZoneInfo('Europe/Moscow')).date()==day else o2)
    f2=store.Fact(2,o2)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t2,o2,o2,ends,(f2,),complete=True)
    with a,a.cursor() as cur:
        assert not store.publish(cur,scope,t1,o1,o2,ends,(f1,),complete=True)
    assert read(a,scope,o2).facts==(f2,)
    # Header + child replacement must be rolled back together.
    t3,o3=issue(a)
    with pytest.raises(RuntimeError):
        with a,a.cursor() as cur:
            assert store.publish(cur,scope,t3,o3,o3,ends,(f1,),complete=True)
            raise RuntimeError('synthetic interruption')
    assert read(b,scope,o3).facts==(f2,)
    if (o2+timedelta(minutes=6)).astimezone(ZoneInfo('Europe/Moscow')).date()==day:
        assert read(b,scope,o2+timedelta(minutes=6)).state=='stale'
    assert read(b,scope,o2+timedelta(minutes=16)).state=='unavailable'
    assert read(b,store.Scope('synthetic',day,'b'*64,(1,2)),o3).state=='unavailable'
    t4,o4=issue(b)
    with b,b.cursor() as cur:
        assert not store.publish(cur,scope,t4,o4,o4,ends,(),verified_empty=True,complete=False)
        assert not store.publish(cur,scope,t4,o4,o4,ends,(store.Fact(3,o4),),complete=True)
        assert store.publish(cur,scope,t4,o4,o4,ends,(),verified_empty=True,complete=True)
    assert read(a,scope,o4).state=='empty'
    assert read(a,scope,o4+timedelta(minutes=6)).state=='unavailable'
    with a,a.cursor() as cur:
        cur.execute("UPDATE wokker_schedule_snapshot SET observed_at=clock_timestamp()-interval '16 minutes',expires_at=clock_timestamp()-interval '2 minutes'")
        assert store.prune(cur)==1
    assert read(b,scope,o4).state=='unavailable'


def test_contradictory_empty_cannot_replace_positive_or_be_served(connections):
    a,b=connections
    t1,o1=issue(a)
    day=o1.astimezone(ZoneInfo('Europe/Moscow')).date()
    scope=store.Scope('synthetic-quality',day,'e'*64,(1,2))
    ends=o1+timedelta(minutes=30)
    fact=store.Fact(1,o1)
    with a,a.cursor() as cur:
        assert store.publish(cur,scope,t1,o1,o1,ends,(fact,),complete=True,source_counts=(1,1))
    t2,o2=issue(b)
    with b,b.cursor() as cur:
        assert not store.publish(cur,scope,t2,o2,o2,ends,(),verified_empty=True,complete=True,source_counts=(1,1))
        assert not store.publish(cur,scope,t2,o2,o2,ends,(),verified_empty=True,complete=True,source_counts=(0,1))
    assert read(a,scope,o2).facts==(fact,)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t2,o2,o2,ends,(),verified_empty=True,complete=True,source_counts=(0,0))
    assert read(a,scope,o2).state=='empty'
    # Simulate a legacy writer persisting contradictory but ticket-matching
    # source counts on an empty observation. All consumers must refuse it.
    with b,b.cursor() as cur:
        cur.execute("UPDATE wokker_schedule_snapshot SET source_counts=%s::bigint[] WHERE point_key=%s",
                    ([t2,1,1],scope.point_key))
    assert read(a,scope,o2).state=='unavailable'


def test_distributed_budget_two_connections_and_owner_token(connections):
    a,b=connections; scope=uuid4(); owners=(uuid4(),uuid4())
    with a,a.cursor() as cur:cur.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(str(scope),))
    barrier=Barrier(2)
    def try_claim(pair):
        conn,owner=pair;barrier.wait(timeout=5)
        with conn,conn.cursor() as cur:return budget.claim(cur,scope,owner)
    with ThreadPoolExecutor(2) as executor:
        result=list(executor.map(try_claim,((a,owners[0]),(b,owners[1]))))
    assert sum(result)==1
    winner=owners[result.index(True)]; loser=owners[result.index(False)]
    with b,b.cursor() as cur:
        assert not budget.finish(cur,scope,False,0,loser)
        assert budget.finish(cur,scope,False,90,winner)
        assert not budget.claim(cur,scope,loser)
        cur.execute('SELECT EXTRACT(epoch FROM not_before-clock_timestamp()) FROM wokker_iiko_budget WHERE scope=%s',(str(scope),))
        assert 85<=float(cur.fetchone()[0])<=90
        cur.execute("UPDATE wokker_iiko_budget SET not_before=clock_timestamp()-interval '1 second' WHERE scope=%s",(str(scope),))
        assert budget.claim(cur,scope,loser)
        assert not budget.finish(cur,scope,False,0,winner)
        assert budget.finish(cur,scope,False,0,loser)

def test_competing_operation_and_point_cooldown(connections):
    a,b=connections; g=uuid4(); s=str(g); owners=(uuid4(),uuid4())
    with a,a.cursor() as c:
        c.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(s,))
        c.executemany('INSERT INTO wokker_iiko_point_gate(budget_scope,point_key) VALUES(%s,%s)',[(s,'alpha'),(s,'beta')])
        assert not budget.claim_operation(c,g,'unknown',owners[0])
    barrier=Barrier(2)
    def race(pair):
        conn,owner=pair;barrier.wait(timeout=5)
        with conn,conn.cursor() as c:return budget.claim_operation(c,g,'alpha',owner)
    with ThreadPoolExecutor(2) as ex: result=list(ex.map(race,((a,owners[0]),(b,owners[1]))))
    assert sum(result)==1
    winner=owners[result.index(True)]; loser=owners[result.index(False)]
    with b,b.cursor() as c:
        assert budget.finish(c,g,False,0,winner)
        assert not budget.claim_operation(c,g,'beta',loser)
        c.execute("UPDATE wokker_iiko_budget SET not_before='-infinity' WHERE scope=%s",(s,))
        assert not budget.claim_operation(c,g,'alpha',loser)
        assert budget.claim_operation(c,g,'beta',loser)
        assert not budget.finish(c,g,False,0,winner)
        assert budget.finish(c,g,False,120,loser)
        assert not budget.claim_operation(c,g,'alpha',winner)

def test_shared_key_backoff_only(connections):
    from utils import iiko_account_hold as h
    a,b=connections; g,z=uuid4(),uuid4()
    with a,a.cursor() as c:
        with pytest.raises(h.CoordinationUnavailable):h.pending(c,g)
        c.executemany('INSERT INTO wokker_iiko_account_hold(scope) VALUES(%s)',[(str(g),),(str(z),)])
        assert h.pending(c,g)==0
    with b,b.cursor() as c:
        assert h.pending(c,g)==0
        h.record(c,g,120)
    with a,a.cursor() as c:
        assert 115<=h.pending(c,g)<=120
        h.record(c,g,1)
        assert 115<=h.pending(c,g)<=120 and h.pending(c,z)==0
        h.record(c,g,90000)
        assert h.pending(c,g)==86401

def test_warm_stands_aside_for_foreground(connections):
    a,b=connections; g,x,y=uuid4(),uuid4(),uuid4()
    with a,a.cursor() as c:
        c.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(str(g),))
        c.execute('INSERT INTO wokker_iiko_point_gate(budget_scope,point_key) VALUES(%s,%s)',(str(g),'alpha'))
        assert budget.foreground_interest(c,g)
    with b,b.cursor() as c:
        assert not budget.claim_warm(c,g,'alpha',x)
        assert budget.claim_operation(c,g,'alpha',y)
        assert budget.finish(c,g,False,0,y)



def test_warm_candidates_skip_cooldown_without_advancing_during_shared_pause(connections):
    first, other = connections
    group, account, owner = uuid4(), uuid4(), uuid4()
    sites = ['point-%02d' % i for i in range(15)]
    with first, first.cursor() as c:
        c.execute('INSERT INTO wokker_iiko_budget(scope) VALUES(%s)',(str(group),))
        c.executemany('INSERT INTO wokker_iiko_point_gate(budget_scope,point_key) VALUES(%s,%s)',[(str(group),k) for k in sites])
        # Without the current account hold record there is no candidate.
        assert budget.warm_keys(c,group,account) == ()
        c.execute('INSERT INTO wokker_iiko_account_hold(scope) VALUES(%s)',(str(account),))
        assert budget.warm_keys(c,group,account) == tuple(sites)
        assert budget.claim_operation(c,group,sites[0],owner)
        assert budget.warm_keys(c,group,account) == ()
        c.execute("UPDATE wokker_iiko_budget SET not_before='-infinity'")
        # A live lease blocks selection even when the global timer has elapsed.
        assert budget.warm_keys(c,group,account) == ()
        assert budget.finish(c,group,False,0,owner)
        assert budget.warm_keys(c,group,account) == tuple(sites[1:])
        assert budget.foreground_interest(c,group)
        assert budget.warm_keys(c,group,account) == ()
        c.execute("UPDATE wokker_iiko_budget SET foreground_until='-infinity'")
        c.execute("UPDATE wokker_iiko_account_hold SET not_before='infinity'")
        assert budget.warm_keys(c,group,account) == ()
        c.execute("UPDATE wokker_iiko_account_hold SET not_before='-infinity'")
        c.execute("INSERT INTO wokker_iiko_point_gate(budget_scope,point_key,not_before) VALUES(%s,'extra','infinity')",(str(group),))
        # Two points are in cooldown, but 16 configured is out of approved bounds.
        assert budget.warm_keys(c,group,account) == ()
        c.execute("DELETE FROM wokker_iiko_point_gate WHERE point_key='extra'")
        assert budget.warm_keys(c,group,account) == tuple(sites[1:])
    # Selection is advisory, never a dispatch permit. A foreground after the
    # independent SELECT must win the actual locked claim on another connection.
    with other, other.cursor() as c:
        assert budget.claim_operation(c,group,sites[1],owner)
    with first, first.cursor() as c:
        assert not budget.claim_warm(c,group,sites[1],uuid4())
        assert budget.warm_keys(c,group,account) == ()


def test_snapshot_source_counts_survive_exact_generation_and_old_schema(connections):
    a,b=connections
    t1,o1=issue(a)
    day=o1.astimezone(ZoneInfo('Europe/Moscow')).date()
    scope=store.Scope('synthetic-counts',day,'c'*64,(1,2))
    ends=o1+timedelta(minutes=30)
    fact=store.Fact(1,o1)
    with a,a.cursor() as cur:
        assert store.publish(cur,scope,t1,o1,o1,ends,(fact,),complete=True,source_counts=(3,2))
    first=read(b,scope,o1)
    assert first.state=='ready' and first.facts==(fact,) and first.source_counts==(3,2)
    # A legacy producer replacing the generation cannot falsely reuse the old counts.
    t2,o2=issue(b)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t2,o2,o2,ends,(fact,),complete=True)
    assert read(a,scope,o2).source_counts is None
    t3,o3=issue(a)
    with pytest.raises(RuntimeError):
        with a,a.cursor() as cur:
            assert store.publish(cur,scope,t3,o3,o3,ends,(fact,),complete=True,source_counts=(4,2))
            raise RuntimeError('interrupted synthetic publication')
    assert read(b,scope,o3).source_counts is None
    # The optional metadata column may not have been provisioned in Amvera yet.
    with a,a.cursor() as cur:
        cur.execute('ALTER TABLE wokker_schedule_snapshot DROP COLUMN source_counts')
    t4,o4=issue(b)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t4,o4,o4,ends,(fact,),complete=True,source_counts=(4,2))
    missing=read(a,scope,o4)
    assert missing.state=='ready' and missing.facts==(fact,) and missing.source_counts is None
    # Idempotently applying the optional schema permits the next complete generation.
    with a,a.cursor() as cur:
        migration=Path('database/iiko_sync_core.sql').read_text(encoding='utf-8')
        cur.execute(migration)
        cur.execute(migration)
    t5,o5=issue(b)
    with b,b.cursor() as cur:
        assert store.publish(cur,scope,t5,o5,o5,ends,(fact,),complete=True,source_counts=(4,2))
    assert read(a,scope,o5).source_counts==(4,2)


def test_fifteen_points_retained_observations_without_fresh_coverage_claim(connections):
    a,b=connections
    # Production writes reject future observations against PostgreSQL clock.
    # Use the disposable server clock and leave midnight rollover to its own test.
    _, now=issue(a)
    local=now.astimezone(ZoneInfo("Europe/Moscow"))
    if local.hour==0 and local.minute<10:
        pytest.skip("15-point same-observation-day rotation crosses midnight")
    day=local.date()
    scopes=[]
    for i in range(15):
        scope=store.Scope(f"point-{i}",day,f"{i:064x}",(5,6))
        ticket,_=issue(a)
        observed=now-timedelta(seconds=i*35)
        facts=() if i==14 else (store.Fact(5,observed-timedelta(minutes=1)),)
        with a,a.cursor() as cur:
            assert store.publish(cur,scope,ticket,observed,observed,now+timedelta(hours=1),facts,
                                 complete=True,verified_empty=not facts)
        scopes.append(scope)
    results=[read(b,scope,now) for scope in scopes]
    assert [r.state for r in results]==["ready"]*9+["stale"]*5+["unavailable"]
    assert all(r.facts for r in results[:14]) and not results[14].facts
    assert all(read(b,scope,now+timedelta(minutes=16)).state=="unavailable" for scope in scopes)
    ticket,_=issue(a)
    with a,a.cursor() as cur:
        assert store.publish(cur,scopes[13],ticket,now,now,now+timedelta(hours=1),
                             (store.Fact(5,now-timedelta(minutes=1)),),complete=True)
    assert read(b,scopes[13],now).state=="ready"


def test_batch_eligibility_15_points_matches_production_per_point_oracle(connections,monkeypatch):
    """Real PostgreSQL JSONB/lateral joins, deterministic source clock, synthetic rows only."""
    from contextlib import contextmanager
    from uuid import UUID
    from psycopg2.extras import RealDictCursor
    from routes import schedule_roster as roster
    from routes.roster_coverage_eligibility import eligible_points
    from utils.iiko_roster_network import load_network_point
    a,b=connections
    now=datetime(2026,12,22,10,tzinfo=timezone.utc);day=now.date()
    keys=[f"test-{n:02}" for n in range(15)]
    def ident(n):return str(UUID(int=n))
    def ids(n):return 1000+n,2000+n
    def shift(n,role=1,start=500,end=600,**extra):
        return {"employee_id":ids(n)[0],"role_id":role,"start":start,"end":end,**extra}
    sites=[{"restaurant_key":k,"organization_id":ident(100+n),"attendance_type_ids":[ident(500)],
            "employees":[{"wokker_user_id":uid,"iiko_employee_id":ident(10000+uid)} for uid in ids(n)]}
           for n,k in enumerate(keys)]
    for name,val in {"WOKKER_SCHEDULE_SUPERVISOR_ROSTER":"1","WOKKER_SCHEDULE_PUBLICATION_START":"2026-12-20",
            "WOKKER_IIKO_ROSTER_WARMUP_ENABLED":"1","WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_ENABLED":"1",
            "WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP":json.dumps({"version":1,"source":"iiko_cloud_attendance",
                    "valid_from":"2026-12-20","valid_until":"2026-12-27","restaurants":sites})}.items():
        monkeypatch.setenv(name,val)
    for k in ("NETWORK_MAP_B64","NETWORK_MAP_GZIP_B64"):
        monkeypatch.delenv("WOKKER_IIKO_ROSTER_ATTENDANCE_"+k,raising=False)
    for k in ("APP_ID","CLIENT_SECRET","API_KEY"):
        monkeypatch.setenv("WOKKER_IIKO_ROSTER_ATTENDANCE_"+k,"synthetic-value")
    monkeypatch.setattr(roster,"_today",lambda:day);monkeypatch.setattr(roster,"_service_now",lambda:now)
    @contextmanager
    def oracle_connection():
        with b:yield b
    monkeypatch.setattr(roster,"get_conn",oracle_connection)
    with a,a.cursor() as cur:
        cur.execute("""CREATE TABLE restaurants(key text PRIMARY KEY,name text,force_status text,territory_manager_id bigint);
          CREATE TABLE positions(id bigint PRIMARY KEY,name text,is_archived boolean DEFAULT false);
          CREATE TABLE users(user_id bigint PRIMARY KEY,restaurant_key text,full_name text,position text,
                 office_employee boolean DEFAULT false,is_fired boolean DEFAULT false,is_super_admin boolean DEFAULT false);
          CREATE TABLE control_guest_identity_history(user_id bigint PRIMARY KEY);
          CREATE TABLE schedule_day_publications(restaurant_key text,work_date date,revision int,shifts jsonb,
                 PRIMARY KEY(restaurant_key,work_date,revision));
          INSERT INTO positions VALUES(1,'Сотрудник',false),(2,'Менеджер',false),(3,'Сотрудник',true)""")
        for n,k in enumerate(keys):
            cur.execute("INSERT INTO restaurants VALUES(%s,%s,%s,1)",(k,"Офис" if n==2 else "Test site","closed" if n==1 else "open"))
            for uid in ids(n):
                first=uid==ids(n)[0]
                cur.execute("""INSERT INTO users(user_id,restaurant_key,full_name,position,office_employee,is_fired)
                            VALUES(%s,%s,%s,%s,%s,%s)""",(uid,keys[10] if first and n==12 else k,"Test worker",
                            "Специалист по стандартам" if first and n==5 else "Сотрудник",first and n==3,first and n==6))
            def publication(rev,rows):
                cur.execute("INSERT INTO schedule_day_publications VALUES(%s,%s,%s,%s::jsonb)",(k,day,rev,json.dumps(rows)))
            if n==4:cur.execute("INSERT INTO control_guest_identity_history VALUES(%s)",(ids(n)[0],))
            if n==7:publication(1,[shift(n,role=2)])
            if n==8:publication(1,[shift(n),shift(n,start=550,end=700)])
            if n==9:publication(1,[shift(n),shift(n,start=600,end=700)])
            if n==10:
                publication(1,[shift(n,role=2)])
                publication(2,[shift(n)])
            if n==11:publication(1,[shift(n,role=3)])
            if n==13:publication(1,[shift(n,role=2,assignment_home=k)])
            if n==14:publication(1,[shift(n,start=500.5)])
    points={k:load_network_point(k,now) for k in keys}
    class CountCursor:
        def __init__(self,cur):self.cur=cur;self.n=0
        def execute(self,*args):self.n+=1;return self.cur.execute(*args)
        def fetchall(self):return self.cur.fetchall()
    for cross in (False,True):
        monkeypatch.setenv("WOKKER_SCHEDULE_CROSS_ASSIGNMENTS_ENABLED","1" if cross else "0")
        expected={k:roster.service_eligible_ids(p) for k,p in points.items()}
        with a,a.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            counter=CountCursor(cur)
            actual=eligible_points(counter,points,day,roster.publication_start(),cross)
            assert counter.n==3
        assert actual==expected and len(actual)==15
        assert actual[keys[1]]==actual[keys[2]]==()
        for n in (3,4,5,6,8,11,12,14):assert actual[keys[n]]==(ids(n)[1],)
        for n in (0,7,9,10):assert actual[keys[n]]==ids(n)
        assert actual[keys[13]]==(ids(13) if cross else (ids(13)[1],))


    # A two-day measurement over the same 15 test points must not manufacture
    # yesterday's values from today's header or translate missing data to zero.
    from routes import roster_cache_coverage as diag
    import time
    env=dict(os.environ)
    test_start=day-timedelta(days=3)
    env["WOKKER_IIKO_ROSTER_ATTENDANCE_NETWORK_MAP"]=json.dumps(
        {"version":1,"source":"iiko_cloud_attendance","valid_from":test_start.isoformat(),
         "valid_until":(day+timedelta(days=2)).isoformat(),"restaurants":sites})
    entries=[(key,"Point "+str(n),n not in {1,2}) for n,key in enumerate(keys)]
    with a,a.cursor() as cur:
        cur.execute("""INSERT INTO users(user_id,restaurant_key,full_name,position)
                       VALUES(6001,%s,'Test unmapped','Сотрудник'),
                             (6002,%s,'Excluded guest','Тайный гость')""",(keys[0],keys[0]))
        scope=store.scope_from_point(load_network_point(keys[0],now,environ=env),ids(0))
        cur.execute("""INSERT INTO wokker_schedule_snapshot(point_key,work_date,scope_rev,ticket,
                           observed_at,expires_at,verified_empty,covered_count,source_counts)
                       VALUES(%s,%s,%s,11,%s,%s,TRUE,2,ARRAY[11,0,0])""",
                    (*scope.db_key(),now,now+timedelta(minutes=15)))
    def measure(day):
        with b,b.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            return diag._day_report(cur, entries,day,now,(env,test_start,True,True),time.monotonic())
    today=measure(day)
    yesterday=measure(day-timedelta(days=1))
    assert len(today["points"])==len(yesterday["points"])==15
    a0,b0=today["points"][0],yesterday["points"][0]
    assert (a0["state"],a0["eligible"],a0["projected"],a0["upstream_rows"])==("fresh_empty",2,0,0)
    assert a0["mapped"]==2 and a0["unmapped_active_cards"]==b0["unmapped_active_cards"]==1
    assert b0["state"]=="no_snapshot" and b0["upstream_rows"] is b0["projected"] is None
    assert today["points"][7]["eligible"]==yesterday["points"][7]["eligible"]==2  # verified role-drift fact candidate
    assert today["points"][8]["eligible"]==1 and yesterday["points"][8]["eligible"]==2  # overlapping plan remains ambiguous
    assert all(set(r)==set(a0) for r in today["points"]+yesterday["points"])
    assert "Test worker" not in repr(today) and "synthetic-value" not in repr(today)


def test_cache_coverage_two_days_and_exact_ticket(connections):
    """Two dates for one point stay independent. No unrelated generation is read."""
    from psycopg2.extras import RealDictCursor
    from routes import roster_cache_coverage as diag
    a,b=connections
    now=datetime(2026,12,22,10,tzinfo=timezone.utc)
    today=now.date()
    wanted=[{"k":"alpha","rev":"a"*64,"ids":[123]}]
    def seed(cur, day, rev, ticket, samples):
        cur.execute("""INSERT INTO wokker_schedule_snapshot(point_key,work_date,scope_rev,ticket,
            observed_at,expires_at,verified_empty,covered_count,source_counts)
            VALUES('alpha',%s,%s,%s,%s,%s,true,1,%s::bigint[])""",
            (day,rev,ticket,now,now+timedelta(minutes=15),samples))
    with a,a.cursor() as cur:
        seed(cur,today,"a"*64,2,[2,0,0])
        seed(cur,today-timedelta(days=1),"a"*64,3,[1,0,0])
        seed(cur,today-timedelta(days=1),"b"*64,4,[4,1,1])
    with b,b.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        def read(day):
            cur.execute(diag._BATCH,(json.dumps(wanted),day))
            row,=cur.fetchall()
            return diag._classify(row,now)
        t,y=read(today),read(today-timedelta(days=1))
        assert t["state"]==y["state"]=="fresh_empty"
        assert t["upstream_rows"]==0 and y["upstream_rows"] is None
        assert t["projected"]==y["projected"]==0
        assert read(today-timedelta(days=2))["state"]=="no_snapshot"
    seen=now-timedelta(minutes=6)
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET observed_at=%s,expires_at=%s
                        WHERE scope_rev=%s""",(seen,now+timedelta(minutes=9),"a"*64))
    def read_at(day):
        with b,b.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute(diag._BATCH,(json.dumps(wanted),day))
            row,=cur.fetchall()
            return diag._classify(row,now)
    t,y=read_at(today),read_at(today-timedelta(days=1))
    assert t["state"]==y["state"]=="stale_empty_unusable"
    assert (t["upstream_rows"],t["upstream_distinct"],t["projected"])==(0,0,None)
    assert y["upstream_rows"] is y["upstream_distinct"] is y["projected"] is None
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET verified_empty=FALSE,source_counts=ARRAY[3,2,1]
                        WHERE work_date=%s AND scope_rev=%s""",(today-timedelta(days=1),"a"*64))
        cur.execute("""INSERT INTO wokker_schedule_fact(point_key,work_date,scope_rev,user_id,started_at)
                        VALUES('alpha',%s,%s,123,%s)""",(today-timedelta(days=1),"a"*64,now-timedelta(days=1)))
    old=read_at(today-timedelta(days=1))
    assert (old["state"],old["upstream_rows"],old["upstream_distinct"],old["projected"])==("stale_positive",2,1,1)
    assert old["observed_at"]==seen.isoformat(timespec="seconds")
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET source_counts=ARRAY[1,2,1]
                        WHERE work_date=%s AND scope_rev=%s""",(today-timedelta(days=1),"a"*64))
    old=read_at(today-timedelta(days=1))
    assert old["projected"]==1 and old["upstream_rows"] is old["upstream_distinct"] is None
    with a,a.cursor() as cur:
        cur.execute("""UPDATE wokker_schedule_snapshot SET expires_at=%s
                        WHERE work_date=%s AND scope_rev=%s""",(now-timedelta(minutes=1),today-timedelta(days=1),"a"*64))
    expired=read_at(today-timedelta(days=1))
    assert expired["state"]=="expired"
    assert expired["projected"] is expired["upstream_rows"] is expired["upstream_distinct"] is None


def test_cache_inventory_excludes_normalized_office_and_closed_points(connections, monkeypatch):
    """PostgreSQL btrim alone misses tabs and non-breaking spaces."""
    from routes import roster_cache_coverage as coverage

    a, b = connections
    scope = str(uuid4())
    with a, a.cursor() as cur:
        cur.execute("CREATE TABLE restaurants(key text PRIMARY KEY, name text, force_status text)")
        cur.execute("INSERT INTO wokker_iiko_budget(scope) VALUES (%s)", (scope,))
        for key, name, status in [
            ("alpha", "Активная точка", "open"), ("closed", "Закрытая", "closed"),
            ("admin", "\u00a0Офис\u00a0", "open"), ("\toffice", "Дирекция", "open"),
            ("blank", "\t", "open"), ("missing", None, None),
        ]:
            if name is not None:
                cur.execute("INSERT INTO restaurants VALUES (%s,%s,%s)", (key, name, status))
            cur.execute("INSERT INTO wokker_iiko_point_gate(budget_scope, point_key) VALUES (%s,%s)",
                        (scope, key))

    env = dict.fromkeys(coverage._FLAGS, "1")
    env["WOKKER_IIKO_ROSTER_OPERATION_SCOPE"] = scope
    settings = (env, date(2026, 1, 1), False, True)
    monkeypatch.setattr(coverage, "_not_before", 0)
    monkeypatch.setattr(coverage, "get_conn", lambda: b)
    monkeypatch.setattr(coverage, "_settings", lambda: settings)
    monkeypatch.setattr(coverage.roster, "enabled", lambda: True)
    result = coverage._measure(settings)
    assert result["state"] == "measured"
    assert (result["gate_points"], result["excluded_inactive_points"]) == (1, 5)
    today = datetime.fromisoformat(result["as_of"]).astimezone(ZoneInfo("Europe/Moscow")).date()
    assert [day["date"] for day in result["days"]] == [today.isoformat(), (today - timedelta(days=1)).isoformat()]
    for day in result["days"]:
        point, = day["points"]
        assert point["restaurant"] == "Активная точка"
        assert point["state"] == "mapping_unavailable" and point["projected"] is None
