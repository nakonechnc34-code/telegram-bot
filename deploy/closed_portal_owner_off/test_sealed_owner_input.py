from datetime import datetime,timedelta,timezone
import base64
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import sealed_owner_input as m

class FakeSmoke:
    class Hold(Exception):pass
    def reserve(self,path):return open(path,"x",encoding="utf-8")
    def write(self,f,r):f.seek(0);f.truncate();json.dump(r,f);f.flush()
    def smoke(self,login,password,ask,preflight):
        assert login=="synthetic" and password=="fixture-password-only!9" and preflight is False
        return 14,22,6
class Fixture(unittest.TestCase):
    def test_one_time_openssl_envelope(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);root.chmod(0o700)
            challenge=root/"challenge";challenge.mkdir(mode=0o700)
            runtime=b"fixture-private-runtime"
            end=datetime.now(timezone.utc)+timedelta(minutes=10)
            v=SimpleNamespace(challenge_dir=str(challenge),approved_one_attempt=True,packet_file=str(root/"packet"),receipt=str(root/"receipt"))
            context=(FakeSmoke(),"synthetic","a"*64,runtime,end,(1,2),lambda *a,**k:None)
            with patch.object(m,"context",return_value=context),contextlib.redirect_stdout(io.StringIO()):
                m.prepare(v)
                ch=json.loads((challenge/"challenge.json").read_bytes());pub=ch["public"]
                pem=m.command(["/usr/bin/openssl","pkey","-in",str(challenge/"private.pem"),"-pubout"])
                key=root/"pub.pem";key.write_bytes(pem)
                payload=bytes.fromhex(pub["nonce"])+b"fixture-password-only!9"
                cipher=m.command(["/usr/bin/openssl","pkeyutl","-encrypt","-pubin","-inkey",str(key),
                    "-pkeyopt","rsa_padding_mode:oaep","-pkeyopt","rsa_oaep_md:sha256","-pkeyopt","rsa_mgf1_md:sha256"],payload)
                m.save(root/"packet",("OWNER_SEALED_PACKET "+pub["nonce"]+" "+base64.b64encode(cipher).decode()).encode())
                m.consume(v)
                self.assertFalse((challenge/"private.pem").exists())
                self.assertTrue((challenge/"used.json").exists())
                self.assertEqual(json.loads((root/"receipt").read_text())["outcome"],"PRIVATE_OWNER_NATIVE_LOGIN_WORKSPACE_LOGOUT_REVOKE_OK")
                with self.assertRaises(m.Hold):m.consume(v)
if __name__=="__main__":unittest.main()
