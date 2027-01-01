import importlib.util,stat,struct,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
def module(p):
    spec=importlib.util.spec_from_file_location(p.stem,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
class ComposedSocket(unittest.TestCase):
    def test_exact_sales_addition_only_and_identity(self):
        for p in (ROOT/"deploy/closed_portal_owner_off/public_employee_full_sales_runtime.py",ROOT/"deploy/sales_full_read_off/public_employee_full_sales_sidecar_runtime.py",ROOT/"deploy/sales_full_read_off/public_employee_guest_composed_runtime.py"):
            m=module(p)
            pg=Path("/fixture-pg")
            d=SimpleNamespace(st_mode=stat.S_IFDIR|0o710,st_dev=1,st_ino=2,st_uid=26,st_gid=26)
            s=SimpleNamespace(st_mode=stat.S_IFSOCK|0o777,st_dev=1,st_ino=3,st_uid=26,st_gid=26)
            ident={"dir_device":1,"dir_inode":2,"dir_uid":26,"dir_gid":26,"socket_device":1,"socket_inode":3,"socket_uid":26,"socket_gid":26}
            u=0xffffffff
            def acl(ids):
                return struct.pack("<I",2)+b"".join(struct.pack("<HHI",t,p,n) for t,p,n in ((1,7,u),*((2,1,i) for i in ids),(4,0,u),(16,1,u),(32,0,u)))
            entry=SimpleNamespace(PG=pg,ACL_XATTR="system.posix_acl_access")
            with patch.object(Path,"lstat",lambda obj:d if obj==pg else s),patch.object(Path,"resolve",lambda obj:obj),patch.object(m.os,"getxattr",return_value=acl((10008,19002))):
                m.verify_composed_socket(entry,{"socket_identity":ident})
                with self.assertRaises(RuntimeError):m.verify_composed_socket(entry,{"socket_identity":dict(ident,socket_inode=4)})
            for ids in ((19002,),(10005,10008,19002),(10008,19002,20000)):
                with patch.object(Path,"lstat",lambda obj:d if obj==pg else s),patch.object(Path,"resolve",lambda obj:obj),patch.object(m.os,"getxattr",return_value=acl(ids)):
                    with self.assertRaises(RuntimeError):m.verify_composed_socket(entry,{"socket_identity":ident})
if __name__=="__main__":unittest.main()
