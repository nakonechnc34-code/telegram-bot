import unittest,tempfile,os
from pathlib import Path
from datetime import datetime,timezone,timedelta
from test_core_sales_standing_publication_off import Standing
import core_sales_standing_publication_off as p
import core_sales_reader_stage_off as s
class Reader(unittest.TestCase):
    @unittest.skipUnless(os.geteuid()==0,"root only disposable filesystem fixture")
    def test_exact_stale_archive_no_public_activation(self):
        f=Standing();f.setUp();q,r,tr,st=f.fixture()
        q.update(hourly_matched_point_days=19,payment_matched_point_days=18)
        projection={k:v for k,v in q.items() if k not in ("source_review_sha256","transfer_receipt_sha256","source_candidate_sha256","source_scope_sha256")}
        r["projection_sha256"]=p.sha(p.enc(projection));q["source_review_sha256"]=p.sha(p.enc(r));tr["projection_sha256"]=r["projection_sha256"];tr["source_review_sha256"]=q["source_review_sha256"];q["transfer_receipt_sha256"]=p.sha(p.enc(tr));st.update(normalized_sha256=p.sha(p.enc(q)),source_review_sha256=q["source_review_sha256"],transfer_receipt_sha256=q["transfer_receipt_sha256"])
        # Use fixture date older than current CI. Never relabel it as live.
        self.assertLess(datetime.fromisoformat(q["completion_receipt_time"]),datetime.now(timezone.utc))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);d=root/s.SOURCE;d.mkdir(mode=0o700)
            raw=[p.enc(x) for x in (q,r,tr,st)]
            for n,b in zip(s.FILES,raw):(d/n).write_bytes(b);os.chmod(d/n,0o400)
            expected=[p.sha(b) for b in raw];proof,files,vals=s.collect(p,root,expected)
            self.assertFalse(proof["public_activation"]);self.assertEqual(proof["unknown_point_days"],6)
            a,h=s.stage(p,root,proof,files,vals,"actual-owner-ref-123")
            self.assertEqual(h["status"],"STALE_LAST_GOOD")
            self.assertEqual((root/s.TARGET/"current.json").read_bytes(),p.enc(a))
            with self.assertRaises(ValueError):s.stage(p,root,proof,files,vals,"actual-owner-ref-123")
if __name__=="__main__":unittest.main()
