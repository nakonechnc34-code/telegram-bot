"""Disposable PG17.12 exact apply plus offline filesystem crash-gate proof."""
from datetime import datetime,timezone,timedelta
import hashlib
import contextlib
import io
import hmac
import os
from pathlib import Path
import secrets
import stat
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import core_authority_reconciliation_review as b
import core_authority_reconciliation_apply as a
import credential_vault_operator as v
import test_core_authority_reconciliation_review as previous
import test_identity_continuation_fixture as fixture

class Apply(unittest.TestCase):
    setUpClass=classmethod(fixture.Cases.setUpClass.__func__)
    setUp=fixture.Cases.setUp
    def load(self):
        x=previous.Cases(methodName="test_exact_rollback_and_synthetic_commit_nonreplay")
        x.account=self.account;x.revision=self.revision;x.fp=self.fp;x.company_fp=self.company_fp
        baseline=x.load()
        proof=dict(old=x.old,new=x.new,diagnostic_attempts=x.steps,revision=x.rev)
        return x,baseline,proof
    def test_exact_commit_readback_fails_replay_and_keeps_held(self):
        x,baseline,p=self.load()
        with self.assertRaises(ValueError):a.commit_sql(b,p,x.sql.encode()+b" ")
        with self.assertRaises(ValueError):a.commit_sql(b,dict(p,revision=str(uuid4())),x.sql.encode())
        self.assertEqual(x.run_sql(x.sql).returncode,0);self.assertEqual(fixture.hashes(),baseline)
        commit=a.commit_sql(b,p,x.sql.encode())
        result=x.run_sql(commit.decode());self.assertEqual(result.returncode,0,result.stderr.decode())
        self.assertEqual(result.stdout.strip(),a.COMMIT_MARK)
        result=x.run_sql(a.readback_sql(b,p));self.assertEqual(result.returncode,0,result.stderr.decode())
        row=a.verify_readback(b,b.decode(result.stdout),p)
        self.assertEqual(len(row["attempts"]),6);self.assertEqual(row["prior_hashes"],p["old"]["prior_hashes"])
        self.assertEqual(a.verify_readback(b,b.decode(x.run_sql(a.readback_sql(b,p)).stdout),p),row)
        actual=fixture.hashes()
        self.assertNotEqual(x.run_sql(commit.decode()).returncode,0)
        self.assertEqual(fixture.hashes(),actual)
        with self.assertRaises(ValueError):a.verify_readback(b,dict(row,two_completed=False),p)
        with self.assertRaises(ValueError):a.verify_readback(b,dict(row,prior_hashes=[]),p)

class NativeConsent(unittest.TestCase):
    def attempt(self,line,foreground=True):
        class Tty(io.StringIO):
            def fileno(self):return 9
        terminal=Tty(line);out=io.StringIO()
        with patch("builtins.open",side_effect=[contextlib.nullcontext(terminal),contextlib.nullcontext(out)]), \
             patch.object(a.os,"isatty",return_value=True),patch.object(a.os,"tcgetpgrp",return_value=1 if foreground else 2), \
             patch.object(a.os,"getpgrp",return_value=1):
            verdict=a.approve("a"*64,"b"*64)
        return verdict,out.getvalue()
    def test_exact_native_digit_and_scope(self):
        verdict,prompt=self.attempt("1\n")
        self.assertTrue(verdict["owner_tty_apply_and_read_only_publication_approved"])
        self.assertFalse(verdict["activation_approved"])
        self.assertIn("a"*64,prompt);self.assertIn("b"*64,prompt)
        self.assertIn("keep gate HELD",prompt);self.assertIn("No iiko calls",prompt)
        self.assertIn("Type exactly 1",prompt)
        for line in ("\n","11\n"," 1\n","1 \n","0\n","1"):
            with self.assertRaises(ValueError):self.attempt(line)
        with self.assertRaises(ValueError):self.attempt("1\n",foreground=False)

@unittest.skipUnless(os.geteuid()==0 and os.getegid()==0,"root only disposable filesystem fixture")
class Publication(unittest.TestCase):
    def make(self,root):
        def new_values():return dict(appId=str(uuid4()),apiKey=secrets.token_hex(16),clientSecret=secrets.token_hex(22))
        binding=secrets.token_hex(32);before=new_values();after=new_values()
        def fp(values):return b.fingerprint_values(values,binding)
        def put(p,obj,uid=0):
            p.write_bytes(b.enc(obj));os.chown(p,uid,uid);p.chmod(0o400)
        for name in ("iiko-credential-vault","iiko-corrected-credential-candidate"):
            d=root/name;d.mkdir(mode=0o700);os.chown(d,0,a.UID);d.chmod(0o750)
        put(root/"iiko-credential-vault"/"credentials.json",dict(binding=binding,credentials=new_values()),a.UID)
        put(root/"iiko-corrected-credential-candidate"/"credentials.json",before,a.UID)
        c=root/"iiko-wokker-core-candidate-off";c.mkdir(mode=0o700)
        put(c/"credentials.json",after)
        r=dict(action="owner_new_core_triplet_candidate_off",prior_auth_index_sha="a"*64,all_three_different=True,
               owner_reported_windows_auth_and_18_organizations=True,active=False,provider_calls=0,db_writes=0,grants_changed=0)
        put(c/"receipt.json",r)
        old=dict(account=str(uuid4()),binding_sha256=b.sha(binding.encode()),old_credential_fingerprint=fp(before)["credential_fingerprint"],
                 old_company_fingerprint=fp(before)["company_fingerprint"])
        p=dict(old=old,new=fp(after),revision=str(uuid4()),candidate_receipt_sha256=b.sha(b.enc(r)),prior_index_sha256="a"*64)
        return p,c
    def test_durable_intent_and_read_only_no_replace(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path);p,c=self.make(root);fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:
                a.clean_targets(fd)
                intent=dict(test_only=True,activation_allowed=False);ip=a.intent_publish(b,v,fd,intent)
                self.assertEqual(b.private(root/a.TARGET/"intent.json",ip),b.enc(intent))
                with self.assertRaises(ValueError):a.clean_targets(fd)
                cp=a.publication(b,v,fd,root,p,"b"*64,ip,"c"*64)
                target=root/a.COLLECTOR;s=target.stat()
                self.assertEqual((s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode)),(0,a.UID,0o750))
                s=(target/"credentials.json").stat()
                self.assertEqual((s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode)),(a.UID,a.UID,0o400))
                rec=b.decode(b.private(target/"receipt.json",cp))
                self.assertEqual(rec["held"],True);self.assertEqual(rec["active"],False)
                self.assertEqual(stat.S_IMODE(c.stat().st_mode),0o700)
                original=(target/"credentials.json").read_bytes()
                with self.assertRaises(ValueError):a.publication(b,v,fd,root,p,"b"*64,ip,"c"*64)
                self.assertEqual((target/"credentials.json").read_bytes(),original)
                self.assertFalse((root/a.TARGET/"index.json").exists())
            finally:os.close(fd)
    def test_candidate_changed_before_publication_holds_without_grant(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path);p,c=self.make(root);fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
            try:
                raw=b.decode((c/"credentials.json").read_bytes());raw["apiKey"]=secrets.token_hex(16)
                (c/"credentials.json").chmod(0o600);(c/"credentials.json").write_bytes(b.enc(raw));(c/"credentials.json").chmod(0o400)
                with self.assertRaises(ValueError):a.publication(b,v,fd,root,p,"b"*64,"d"*64,"c"*64)
                self.assertFalse((root/a.COLLECTOR).exists())
            finally:os.close(fd)
