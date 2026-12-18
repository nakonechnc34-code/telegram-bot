from pathlib import Path
import subprocess
import sys

from routes import portal_access,portal_pilot,wokker_native_home,wokker_native_orders
from utils import portal_staff_orders_policy as pure
from utils.portal_policy import ENTRY_ACTION,Role,Scope,action_scope


def test_pure_policy_import_does_not_read_config_db_or_dotenv():
    root=str(Path(__file__).resolve().parents[1])
    script="""
import sys
sys.path.insert(0,sys.argv[1])
class Reject:
    def find_spec(self,name,*args):
        if name.split(".")[0] in {"db","config","dotenv","routes","aiohttp","psycopg2"}:
            raise AssertionError("operational import: "+name)
sys.meta_path.insert(0,Reject())
from utils.portal_staff_orders_policy import role_for, staff_module_allowed, queue_reader
assert role_for(" HR–специалист ") is __import__("utils.portal_policy",fromlist=["Role"]).Role.HR
assert staff_module_allowed({"position":"сотрудник"})
assert queue_reader({"position":"территориальный управляющий"}) is __import__("utils.portal_policy",fromlist=["Role"]).Role.TERRITORY
"""
    cp=subprocess.run([sys.executable,"-I","-c",script,root],env={},capture_output=True,timeout=10)
    assert cp.returncode==0,cp.stderr.decode()


def test_extracted_role_aliases_and_staff_orders_parity():
    cases={
        "Управляющий сменой":Role.MANAGER,"Территориальный управляющий":Role.TERRITORY,
        " HR–специалист ":Role.HR,"hr специалист":Role.HR,
        "Руководитель проекта":Role.PROJECT,"Тайный гость":Role.GUEST,"Сотрудник":Role.EMPLOYEE,
        "Повар горячего цеха":Role.OTHER,"Аудитор":Role.OTHER,"unknown":Role.OTHER,
    }
    for position,expected in cases.items():
        for super_admin in (False,True):
            for fired in (False,True):
                row={"position":position,"is_super_admin":super_admin,"is_fired":fired}
                role=Role.OWNER if super_admin else expected
                assert pure.role_for(position,super_admin) is role
                assert portal_access.role_for(position,super_admin) is role
                staff=action_scope(role,ENTRY_ACTION["staff"])!=Scope.NONE
                assert portal_pilot.module_allowed(row,"staff")==staff
                assert ("staff" in portal_pilot.connected_for(row,primary=True)[1])==staff
                expected_native=staff and role!=Role.GUEST and position!="Аудитор"
                assert pure.native_staff_access(row)==expected_native
                access=wokker_native_home.home_access(row)
                assert access["news"]==access["directory"]==expected_native
                expected_queue=role if not fired and role in (Role.TERRITORY,Role.OWNER) else None
                assert pure.queue_reader(row)==wokker_native_orders.queue_reader(row)==expected_queue


def test_lazy_security_package_exports_keep_existing_identity():
    from utils import hash_password, sanitize_html, verify_password
    from utils import security
    assert (hash_password, sanitize_html, verify_password) == (
        security.hash_password, security.sanitize_html, security.verify_password
    )
