import json,unittest,hashlib
from sales_full_peer_review import candidate,phase,acl,UID,PORTAL_UID,CONTROL_UID,HBA_DELTA,IDENT_DELTA,CONTROL_DELTA,ANDROID_SHA,ANDROID_BLOB,ANDROID_CADDY_SHA,GUEST_SHA,GUEST_BLOB
from private_reader_runtime import validate,FORMAT,FILES,GID,VIEW_DIGEST,sha
from local_history_authority import build,COUNTS,FOCUS,PRIOR_REPORT,TARGET
from datetime import datetime,timezone
def d(b):return hashlib.sha256(b).hexdigest()
class Peer(unittest.TestCase):
    def test_android_profile_and_uid_disjoint(self):
        import sales_full_composed_restart_guard as guard
        self.assertEqual((UID,GID),(10008,11008));self.assertNotIn(UID,{10005,10006,10007,19002})
        self.assertEqual(ANDROID_SHA,"e12f952b35b7aeea1a6ef14533961424f666710762eb026fb2f4207ff588b1cf")
        self.assertEqual(ANDROID_BLOB,"06865d26d3cd7690398dfbeceac213f9268b81fd")
        self.assertEqual(ANDROID_CADDY_SHA,"4070f69c0128c4d68b93251e9308a66b4d1ea1570cb1949b618fde6c7e19b84f")
        self.assertEqual(GUEST_SHA,"1f07106becb34d77d460c897fced7ec47a8bd2f3525de52e72f276a784160e80")
        self.assertEqual(GUEST_BLOB,"a0f5aef19eded53ab4b9ca5bd892f4c133ea6a69")
        self.assertIn(b"sales_full_composed_restart_guard.py run",guard.DROP_BODY)
    def test_exact_delta_preserves_control_and_preview(self):
        for active in (False,True):
            n=b"NATIVE\n";p=b"PREVIEW\n";h=n+p+(CONTROL_DELTA if active else b"")+b"REJECT\n";i=b"identity\n";a=acl({PORTAL_UID,CONTROL_UID} if active else {PORTAL_UID})
            old=(h,i,a);new=candidate(h,i,n,p,a,active)
            self.assertEqual(new[0],n+p+(CONTROL_DELTA if active else b"")+HBA_DELTA+b"REJECT\n");self.assertEqual(new[1],i+IDENT_DELTA)
            self.assertEqual(new[2],acl(({PORTAL_UID,CONTROL_UID} if active else {PORTAL_UID})|{UID}))
            self.assertEqual(phase(*old,False,old,new),"BASELINE")
            self.assertEqual(phase(old[0],new[1],old[2],False,old,new),"IDENT_STAGED")
            self.assertEqual(phase(new[0],new[1],old[2],False,old,new),"HBA_STAGED")
            self.assertEqual(phase(*new,False,old,new),"ACL_STAGED");self.assertEqual(phase(*new,True,old,new),"PRIVATE_LOGIN")
            with self.assertRaises(RuntimeError):phase(new[0],old[1],old[2],False,old,new)
            with self.assertRaises(RuntimeError):phase(*old,True,old,new)
            with self.assertRaises(RuntimeError):candidate(h,i,n,p,acl({PORTAL_UID,UID}),active)
    def test_runtime_alternate_proof_and_key(self):
        now=datetime(2027,1,1,18,tzinfo=timezone.utc)
        raw=("\n".join([*(f"PROTECTED|{n}|{v}|{d(n.encode())}" for n,v in COUNTS.items()),TARGET,*(f"LOCAL_CONFIG|{n}|3|{d(n.encode())}" for n in FOCUS)])+"\n").encode()
        c={"kind":"SALES_LOCAL_HISTORY_CONTINUITY_REVIEW_V1","prior_report_id":PRIOR_REPORT,"target_system_identifier":"7725413652487463386","local_target_sha256":d(raw),"reviewed_at":now.isoformat(),"supporting_receipt_sha256":["a"*64,"b"*64],"approval_reference":"fixture-owner-review","raw_source_receipts_missing":True,"no_sales_business_writer_observed":True,"no_sales_business_write_since_transfer_attested":True,"owner_approved_restored_local_read_only":True,"source_target_machine_verified":False}
        cb=json.dumps(c).encode();proof=json.dumps(build(raw,d(raw),cb,d(cb),now)).encode()
        files={f:f.encode() for f in FILES};key=b"k"*32
        r={"format":FORMAT,"source_head":"a"*40,"code_sha256":{f:sha(b) for f,b in files.items()},"historical_boundary_sha256":sha(proof),"peer_key_sha256":sha(key),"view_digest":VIEW_DIGEST,"reader_uid":UID,"reader_gid":GID,"portal_uid":PORTAL_UID,"database_oid":5,"target_system_identifier":"7725413652487463386","approval_reference":"fixture-peer-review","provider_calls":False,"business_writes":False,"publication_allowed":False,"current_source_mode":"OFF"}
        _,boundary=validate(json.dumps(r).encode(),proof,key,files)
        self.assertFalse(boundary.meta()["source_target_machine_verified"])
        with self.assertRaises(RuntimeError):validate(json.dumps(r).encode(),proof,b"x"*32,files)
        r["publication_allowed"]=True
        with self.assertRaises(RuntimeError):validate(json.dumps(r).encode(),proof,key,files)
if __name__=="__main__":unittest.main()
