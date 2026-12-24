from datetime import datetime,timedelta,timezone
from pathlib import Path
import tempfile,unittest,os
from utils.vendor_visible_robot import pack_observation
from utils.vendor_observation_outbox import ObservationOutbox,ObservationError,clean_comment,render
from utils import yandex_collector_contract as c
from scripts.vendor_visible_robot import local_outbox_key

NOW=datetime(2026,12,24,11,tzinfo=timezone.utc)
M={"a":"Адрес А","b":"Адрес Б"}
N={"a":"Точка А","b":"Точка Б"}
KEY=b"x"*32
B="verified_binding_revision"
def row(n,rating=5,day="Сегодня"):
    return {"order":f"Заказ № 261224-{n:07d}","address":M["a"],"day":day,"rating":rating}
def obs(rows,t):
    hi=t.astimezone(c.MOSCOW).date()
    return pack_observation(M,rows,len(rows),t,hi-timedelta(days=1),hi)

class CommentTests(unittest.TestCase):
    def test_guest_comment_is_optional_escaped_and_bounded(self):
        r={"rating":2,"order_number":"261224-0000001"}
        self.assertNotIn("Комментарий гостя",render(r,"Альфа"))
        raw="Суп <острый> & холодный. Телефон +7 (999) 123-45-67, test@example.com"
        cleaned=clean_comment(raw)
        self.assertNotIn("999",cleaned);self.assertNotIn("example.com",cleaned)
        self.assertIn("Суп &lt;острый&gt; &amp; холодный",render(r,"Альфа",cleaned))
        self.assertIsNone(clean_comment("  "))
        self.assertLessEqual(len(clean_comment("а"*2000)),1201)
        with self.assertRaises(ValueError):clean_comment({"text":"bad"})

class OutboxTests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory();self.addCleanup(self.dir.cleanup)
        self.path=Path(self.dir.name)/"outbox.sqlite";self.q=None;self.open()
    def open(self):
        if self.q:self.q.close()
        self.q=ObservationOutbox(self.path,M,N,KEY,B)
    def tearDown(self):
        self.q.close()
    def put(self,rows,m):
        t=NOW+timedelta(minutes=m)
        return self.q.accept(obs(rows,t),t)
    def test_local_key_persists(self):
        d=Path(self.dir.name)/"identity"
        one=local_outbox_key(d);two=local_outbox_key(d)
        self.assertEqual(one,two);self.assertEqual(len(one),32)
        if os.name!="nt":self.assertEqual((d/"identity.key").stat().st_mode & 0o077,0)
    def test_silent_live_restart(self):
        self.assertEqual(self.put([row(1)],0)["new_order_observations_queued"],0)
        self.assertEqual(self.put([row(1),row(2,2),row(3,5)],5)["new_order_observations_queued"],2)
        self.open();sent=[]
        fn=lambda binding,msg:sent.append(msg) or len(sent)
        t=NOW+timedelta(minutes=6)
        self.assertEqual(self.q.dispatch_one(t,lambda:B,fn),"sent")
        self.assertEqual(self.q.dispatch_one(t,lambda:B,fn),"sent")
        self.assertEqual(self.q.dispatch_one(t,lambda:B,fn),"empty")
        self.assertEqual(len(sent),2);self.assertTrue(any("Жалоба" in x and "261224-0000002" in x for x in sent))
        self.assertTrue(all("Дата отзыва" not in msg for msg in sent))
        self.open();self.assertEqual(self.put([row(1),row(2,2),row(3,5)],10)["new_order_observations_queued"],0)
        self.assertEqual(self.q.dispatch_one(NOW+timedelta(minutes=11),lambda:B,fn),"empty")
    def test_removed_changed_reappeared_and_yesterday(self):
        self.put([row(1)],0);self.put([row(1),row(2,2),row(3,3)],5)
        self.put([row(1),row(3,5),row(4,4,"Вчера")],10)
        self.open();self.assertEqual(self.put([row(1),row(2,2),row(3,5),row(4,4,"Вчера")],15)["new_order_observations_queued"],0)
        self.assertEqual(self.q.dispatch_one(NOW+timedelta(minutes=16),lambda:B,lambda *_:self.fail("sent")),"empty")
    def test_uncertain_never_retry_and_auth(self):
        self.put([row(1)],0);self.put([row(1),row(2)],5);t=NOW+timedelta(minutes=6)
        with self.assertRaises(ObservationError):self.q.dispatch_one(t,lambda:"wrong",lambda *_:self.fail("sent"))
        def timeout(*_):raise TimeoutError
        self.assertEqual(self.q.dispatch_one(t,lambda:B,timeout),"unconfirmed")
        self.open();self.assertEqual(self.q.dispatch_one(t,lambda:B,lambda *_:self.fail("retried")),"empty")
    def test_stale_snapshot_and_replay(self):
        self.put([row(1)],0);self.put([row(1),row(2)],5)
        with self.assertRaises(ObservationError):self.put([row(1),row(2)],5)
        with self.assertRaises(ObservationError):self.q.dispatch_one(NOW+timedelta(minutes=16),lambda:B,lambda *_:self.fail("sent"))

if __name__=="__main__":unittest.main()
