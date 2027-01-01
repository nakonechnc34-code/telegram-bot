import importlib.util
import pathlib
import os
import struct
import stat
import tempfile
import unittest
from unittest.mock import patch, call
P=pathlib.Path(__file__).with_name("private_owner_peer_stage.py")
spec=importlib.util.spec_from_file_location("peer",P)
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class Peer(unittest.TestCase):
    def test_exact_rules(self):
        lines=m.HBA_PREFIX.decode().splitlines()[1:]
        self.assertEqual(len(lines),4)
        roles=",".join(m.APP_ROLES)
        self.assertEqual(lines,["local postgres "+roles+" peer map="+m.MAP,"local all "+roles+" reject","host all "+roles+" 0.0.0.0/0 reject","host all "+roles+" ::/0 reject"])
        self.assertEqual(m.IDENT_SUFFIX.decode().strip().splitlines()[1:],[m.MAP+" "+m.ACCOUNT+" "+r for r in m.APP_ROLES])
    def test_role_changes_only_two(self):
        with patch.object(m,"pg") as pg:
            m.alter(True);m.alter(False)
            for x,mode in zip(pg.call_args_list,("LOGIN CONNECTION LIMIT 2","NOLOGIN CONNECTION LIMIT 0")):
                self.assertEqual(x,call("BEGIN;"+"".join("ALTER ROLE "+r+" "+mode+";" for r in m.APP_ROLES)+"COMMIT;"))
    def test_rollback_restore_refuses_drift(self):
        with patch.object(m,"config",return_value=(b"unexpected",None)),patch.object(m,"atomic") as a:
            m.restore(m.HBA,b"old",b"new",None)
            a.assert_called_once_with(m.HBA,b"new",b"old",None)
    def test_rollback_attempts_each_step(self):
        with patch.object(m,"alter",side_effect=RuntimeError),patch.object(m,"restore") as restore,patch.object(m,"reload") as reload,patch.object(m,"verify_roles") as verify,patch.object(m,"restore_acl") as acl:
            self.assertFalse(m.rollback(b"h",None,b"i",None,{"id":1}))
            self.assertEqual(restore.call_count,2);reload.assert_called_once();verify.assert_called_once_with(False);acl.assert_called_once_with({"id":1})
    def test_ephemeral_proof_network_none(self):
        with patch.object(m,"cmd",return_value="PRIVATE_PEER_TWO_ROLE_LOGIN_OK") as cmd:
            m.proof("sha256:"+"a"*64)
            a=cmd.call_args.args[0]
            self.assertIn("--rm",a);self.assertEqual(a[a.index("--network")+1],"none")
            self.assertEqual(a[a.index("--user")+1],"19001:19001")
            self.assertEqual(a[a.index("--entrypoint")+1],"python")
            self.assertNotIn("-p",a)
    def test_acl_only_named_uid(self):
        self.assertEqual(m.ACL_BEFORE,"user::rwx\ngroup::---\nother::---")
        self.assertEqual(m.ACL_AFTER,"user::rwx\nuser:19001:--x\ngroup::---\nmask::--x\nother::---")
        self.assertEqual(struct.unpack("<I",m.ACL_EXTENDED_RAW[:4]),(2,))
        self.assertEqual(struct.unpack("<HHI",m.ACL_EXTENDED_RAW[12:20]),(2,1,19001))
    def test_linux_kernel_acl_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            os.chmod(d,0o700)
            fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:
                self.assertEqual(m.read_acl_fd(fd),m.ACL_BEFORE)
                os.setxattr(fd,m.ACL_XATTR,m.ACL_EXTENDED_RAW)
                self.assertEqual(m.read_acl_fd(fd),m.ACL_AFTER)
                self.assertEqual(stat.S_IMODE(os.fstat(fd).st_mode),0o710)
                os.setxattr(fd,m.ACL_XATTR,m.ACL_BASE_RAW)
                self.assertEqual(m.read_acl_fd(fd),m.ACL_BEFORE)
                self.assertEqual(stat.S_IMODE(os.fstat(fd).st_mode),0o700)
            finally:os.close(fd)
    def test_plan_canonical(self):
        self.assertEqual(m.sha(m.canonical({"b":2,"a":1})),m.sha(m.canonical({"a":1,"b":2})))
if __name__=="__main__":unittest.main()
