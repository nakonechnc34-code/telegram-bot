import unittest
from datetime import datetime,timedelta,timezone,date
from current_source import CurrentSource,IndexedSource,BASE_KEYS,enc,sha,roster_digest
from test_current_source import make,indexed
LIVE="CORE_COMPLETED_GENERATION_LIVE_LEDGER_VERIFIED_PRIVATE_ONLY"
TRANSFER="CORE_LIVE_LEDGER_VERIFIED_NORMALIZED_SOURCE_STAGED_OFF"
def live_fixture(src,batch=0,mutate=None,transfer_mutate=None):
    data={k:src.document[k] for k in BASE_KEYS};proj=sha(enc(data));cp="d"*64;scope="c"*64
    review=dict(version=1,action=LIVE,generation_batch=batch,policy_sha256="b"*64,scope_sha256=scope,
      root_live_ledger_sha256="e"*64,after_snapshot_sha256="f"*64,candidate_sha256=cp,
      recorded_cycles=[dict(batch=batch,intent_sha256="1"*64,result_sha256="2"*64,outcome="SUCCESS",new_attempts=6,candidate_sha256=cp,payment_partial_sha256="3"*64)],
      prior_cycles_sha256=sha(enc([])) if batch==0 else "4"*64,attempts_total=38+6*(batch+1),projection_sha256=proj,publication_allowed=False,metrics_qualified=False,
      **{k:data[k] for k in ("present_point_days","unknown_point_days","hourly_matched_point_days","payment_matched_point_days","payment_partial_point_days")})
    if mutate:mutate(review)
    rb=enc(review)
    transfer=dict(version=1,action=TRANSFER,source_review_sha256=sha(rb),scope_sha256=scope,candidate_sha256=cp,projection_sha256=proj,owner_approval_reference="fixture-approved",publication_allowed=False,metrics_qualified=False)
    if transfer_mutate:transfer_mutate(transfer)
    tb=enc(transfer);nb=enc(dict(data,source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tb),source_candidate_sha256=cp,source_scope_sha256=scope))
    sb=enc(dict(normalized_sha256=sha(nb),source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tb),publication_allowed=False))
    exp=dict(normalized_sha256=sha(nb),source_review_sha256=sha(rb),transfer_receipt_sha256=sha(tb),stage_result_sha256=sha(sb))
    return CurrentSource.parse(nb,rb,tb,sb,exp)
class LiveLedger(unittest.TestCase):
    def test_exact_live_receipt_and_distinct_authority(self):
        src=live_fixture(make())
        self.assertEqual(src.authority,LIVE)
        self.assertEqual(src.meta()["source_authority"],LIVE)
        self.assertFalse(src.meta()["unknown_is_zero"])
        self.assertEqual(live_fixture(make(),batch=159).authority,LIVE)
    def test_old_closed_remains_readable_and_v2_keeps_prior_unknown_separate(self):
        now=datetime.now(timezone.utc);old=make(at=now-timedelta(days=1));new=live_fixture(make(at=now,unknown=True),batch=1)
        idx=indexed([old,new]);sources={s.generation:s for s in (old,new)};view=IndexedSource(idx,new,sources.__getitem__)
        past=old.dates[0];overlap=old.dates[1];cutoff=date.fromisoformat(past)-timedelta(days=1)
        view.require(("a",),(date.fromisoformat(past),date.fromisoformat(past)),cutoff,roster_digest(new.names),now)
        self.assertEqual(view.meta(("a",),{past})["selected_generations"][0]["source_authority"],old.authority)
        self.assertEqual(view.last_known_status("a",overlap)["status"],"LAST_KNOWN_NOT_LIVE")
        with self.assertRaises(RuntimeError):view.rows(("a",),cutoff,{overlap})
    def test_reject_live_and_closed_action_mix_or_unverified_ledger(self):
        src=make()
        for mut in (lambda r:r.update(publication_allowed=True),lambda r:r.update(root_live_ledger_sha256="0"*64),lambda r:r.update(generation_batch=True),lambda r:r.update(generation_batch=166),lambda r:r.update(attempts_total=43),lambda r:r.update(attempts_total=1001),lambda r:r.update(prior_cycles_sha256="9"*64),lambda r:r["recorded_cycles"][0].update(new_attempts=5),lambda r:r["recorded_cycles"][0].update(outcome="PARTIAL"),lambda r:r["recorded_cycles"][0].update(candidate_sha256="b"*64),lambda r:r.update(held38_review_sha256="b"*64),lambda r:r.update(present_point_days=28)):
            with self.assertRaises(RuntimeError):live_fixture(src,mutate=mut)
        with self.assertRaises(RuntimeError):live_fixture(src,transfer_mutate=lambda t:t.update(action="CORE_COMBINED_METRIC_NORMALIZED_SOURCE_STAGED_OFF"))
if __name__=="__main__":unittest.main()
