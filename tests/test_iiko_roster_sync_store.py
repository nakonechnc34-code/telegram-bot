import unittest
from datetime import datetime,timedelta,timezone
from utils import iiko_roster_sync_store as store


class Cursor:
    def __init__(self, rows=()):self.rows=list(rows);self.calls=[]
    def execute(self,*args):self.calls.append(args)
    def fetchall(self):return self.rows
    def fetchone(self):return self.rows[0] if self.rows else None
    def executemany(self,*args):self.calls.append(args)


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.observed=datetime(2026,12,22,10,tzinfo=timezone.utc)
        self.scope=store.Scope('synthetic',self.observed.date(),'a'*64,(1,2))
        self.fact=store.Fact(1,self.observed-timedelta(minutes=2))
        self.expires=self.observed+timedelta(minutes=15)

    def row(self,fact=None,empty=False,covered=2,source_counts=None,ticket=2):
        return (self.observed,self.expires,empty,covered,
                fact.user_id if fact else None,fact.started_at if fact else None,fact.ended_at if fact else None,ticket,source_counts)

    def test_exact_fresh_stale_expired_and_empty(self):
        cursor=Cursor([self.row(self.fact)])
        self.assertEqual(store.read(cursor,self.scope,self.observed).state,'ready')
        self.assertEqual(store.read(cursor,self.scope,self.observed+timedelta(minutes=5)).state,'stale')
        self.assertEqual(store.read(cursor,self.scope,self.expires).state,'unavailable')
        cursor=Cursor([self.row(empty=True)])
        self.assertEqual(store.read(cursor,self.scope,self.observed).state,'empty')
        self.assertEqual(store.read(cursor,self.scope,self.observed+timedelta(minutes=5)).state,'unavailable')
        for malformed in (self.row(store.Fact(3,self.observed)), self.row(self.fact,empty=True),
                          self.row(covered=1,empty=True), self.row(self.fact,covered=1)):
            self.assertEqual(store.read(Cursor([malformed]),self.scope,self.observed).state,'unavailable')
        self.assertEqual(store.read(Cursor([self.row(self.fact)]*2),self.scope,self.observed).state,'unavailable')

    def test_count_provenance_matches_fact_generation_and_bounds(self):
        for raw,expected in (([2,3,2],(3,2)),(None,None),([1,3,2],None),
                             ([2,1,2],None),([2,4,3],None),([2,401,1],None),
                             ([2,1,False],None),([True,1,1],None),([2,0,0],None)):
            result=store.read(Cursor([self.row(self.fact,source_counts=raw)]),self.scope,self.observed)
            self.assertEqual((result.state,result.source_counts),('ready',expected))
        row=self.row(empty=True,source_counts=[2,0,0])
        self.assertEqual(store.read(Cursor([row]),self.scope,self.observed).source_counts,(0,0))
        self.assertIsNone(store.read(Cursor([row]),self.scope,self.observed+timedelta(minutes=6)).source_counts)

    def test_optional_counts_written_only_on_installed_schema_winning_ticket(self):
        args=(self.scope,2,self.observed,self.observed,self.expires,(self.fact,))
        for cols,sample,expected in (([(2,False)],(2,1),False),([(2,True)],(2,1),True),
                                     ([(2,True)],(2,5),False),([],(2,1),False)):
            cur=Cursor(cols)
            self.assertEqual(store.publish(cur,*args,complete=True,source_counts=sample),bool(cols))
            saved=[call for call in cur.calls if 'SET source_counts' in call[0]]
            self.assertEqual(bool(saved),expected)
            if expected:self.assertEqual(saved[0][1],([2,2,1],*self.scope.db_key(),2))

    def test_incomplete_or_invalid_facts_never_write_rows(self):
        cursor=Cursor([(2,)])
        args=(cursor,self.scope,2,self.observed,self.observed,self.expires)
        self.assertFalse(store.publish(*args,(self.fact,),complete=False))
        self.assertFalse(store.publish(*args,(self.fact,self.fact),complete=True))
        self.assertFalse(store.publish(*args,(store.Fact(3,self.observed),),complete=True))
        self.assertFalse(store.publish(*args,(),complete=True,verified_empty=False))
        self.assertFalse(cursor.calls)
        self.assertTrue(store.publish(*args,(self.fact,),complete=True))
        self.assertEqual(len(cursor.calls),3)

    def test_old_writer_must_not_delete_child_rows(self):
        cursor=Cursor([])
        self.assertFalse(store.publish(cursor,self.scope,1,self.observed,self.observed,self.expires,
                                      (self.fact,),complete=True))
        self.assertEqual(len(cursor.calls),1)

if __name__=='__main__':unittest.main()
