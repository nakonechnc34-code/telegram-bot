import unittest
from datetime import datetime,timezone
from uuid import uuid4
import core_persistent_authority_mint_off as mint
import core_standing_supervisor_off as m
class Mint(unittest.TestCase):
    def test_exact_owner_standing_scope_no_replay(self):
        t=datetime.now(timezone.utc);p=dict(action="CORE_STANDING_SUCCESSOR_EXACT_REVIEW_NO_PROVIDER_NO_DATABASE",provider_allowed=False,publication_allowed=False,previous_owner_reference="old-owner-reference",account=str(uuid4()),revision=str(uuid4()),credential_fingerprint="a"*64,company_fingerprint="b"*64,binding_sha256="c"*64)
        a=mint.build(m,p,"new-standing-ref","d"*64,t.isoformat(),"UNTIL_REVOKED",False,t)
        self.assertIsNone(a["active_until"]);self.assertFalse(a["allow_live_scoped_reader_transfer"]);self.assertFalse(a["allow_known_finite_429_new_generation"])
        with self.assertRaises(ValueError):mint.build(m,p,"old-owner-reference","d"*64,t.isoformat(),"UNTIL_REVOKED",False,t)
if __name__=="__main__":unittest.main()
