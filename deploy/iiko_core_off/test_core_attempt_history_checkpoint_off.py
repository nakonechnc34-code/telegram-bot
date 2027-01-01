import unittest
from uuid import uuid4
import core_attempt_history_checkpoint_off as m
class Checkpoint(unittest.TestCase):
    def setUp(self):
        self.account=str(uuid4());self.rev=str(uuid4());self.old=dict(request=str(uuid4()),digest="a"*64,method="/api/v2/access_token",lane="sales",state="complete",limited_recorded=False)
        self.c=m.checkpoint(self.account,self.rev,True,False,"b"*64,[self.old]);self.req=str(uuid4())
    def event(self,c,kind,old,new):
        return dict(account=self.account,revision=self.rev,seq=c["event_seq"]+1,kind=kind,request=new["request"],old=old,new=new,previous_event_sha256=c["chain_head_sha256"])
    def test_append_claim_finish_late_429_no_replay(self):
        new=dict(self.old,request=self.req,digest="c"*64,state="claimed")
        b=m.append(self.c,self.event(self.c,"CLAIM",None,new));self.assertEqual(m.summary(b)["attempt_count"],2);self.assertEqual(m.summary(b)["unsettled"],1)
        finish=dict(new,digest="d"*64,state="complete")
        c=m.append(b,self.event(b,"FINISH",new["digest"],finish))
        late=dict(finish,digest="e"*64,limited_recorded=True)
        d=m.append(c,self.event(c,"LIMITED_FEEDBACK",finish["digest"],late))
        self.assertEqual(m.summary(d)["attempt_count"],2);self.assertEqual(m.summary(d)["event_seq"],3)
        self.assertEqual(d["latest_rows"][self.old["request"]],self.old)
        self.assertNotEqual(c["chain_head_sha256"],d["chain_head_sha256"])
        with self.assertRaises(ValueError):m.append(d,self.event(d,"CLAIM",None,new))
        with self.assertRaises(ValueError):m.append(d,self.event(d,"LIMITED_FEEDBACK",late["digest"],dict(late,digest="f"*64)))
    def test_checkpoint_no_claimed_or_old_mutation(self):
        with self.assertRaises(ValueError):m.checkpoint(self.account,self.rev,False,False,"b"*64,[self.old])
        with self.assertRaises(ValueError):m.checkpoint(self.account,self.rev,True,True,"b"*64,[self.old])
        with self.assertRaises(ValueError):m.checkpoint(self.account,self.rev,True,False,"b"*64,[dict(self.old,state="claimed")])
        with self.assertRaises(ValueError):m.append(self.c,self.event(self.c,"DELETE",self.old["digest"],self.old))
if __name__=="__main__":unittest.main()
