"""Isolated root fixture for guarded transition ordering, no real server."""
import importlib.util
import os
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];HERE=Path(__file__).resolve().parent
assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted" and os.geteuid()==0
with tempfile.TemporaryDirectory() as d:
    p=Path(d)
    for f in HERE.glob("*.py"):
        if f.name in ("control_peer_transition_android_off.py","control_peer_review_off.py","control_composed_restart_guard.py"):shutil.copyfile(f,p/f.name)
    spec=importlib.util.spec_from_file_location("transition_fixture",p/"control_peer_transition_android_off.py");m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    for f in m.COPY_FILES:
        if not (p/f).exists():shutil.copyfile(HERE/f,p/f)
    assert set(m.source_files(p))==set(m.COPY_FILES)
    x=p/"employee_control_mount.py";old=x.read_bytes();x.write_bytes(old+b"\n")
    try:m.source_files(p)
    except RuntimeError:pass
    else:raise AssertionError("altered exact source accepted")
    x.write_bytes(old)
    args=m.source_args({"base_image_id":"sha256:"+"a"*64})
    assert args[args.index("--network")+1]=="none" and args[args.index("--user")+1]=="10005:11005" and "--read-only" in args
    assert "--env" not in args and "-p" not in args and "--publish" not in args and "--pull" in args
    log=[]
    class PG:
        HBA="HBA";IDENT="IDENT"
        def pg(self,sql):
            log.append(sql)
            if "count(*)" in sql:return "0"
            if "rolcanlogin,rolpassword" in sql:return "t|t|t"
            return "t"
        def reload(self):log.append("reload")
    pg=PG()
    aq={"approval_pin":"1"*64,"plan_pin":"android"};prev={"approval_pin":"2"*64};r={"approval_pin":"3"*64}
    holder={}
    class Android:
        DROP_BODY=b"android-drop"
        def raw(self,*a):return m.guard.DROP_BODY
        def get_state(self,**kw):return aq,{},None,holder["u"],holder["base"]
        def profile(self,*a):log.append("profile");return "cid"
    class UI:
        def replace_drop(self,old,new):log.append(("drop",old,new))
    a=Android();u=UI();b=SimpleNamespace(command=lambda argv:log.append(tuple(argv)));h=SimpleNamespace(verify_map=lambda p:log.append("old-map"))
    op=SimpleNamespace(config=lambda:(b"android-caddy",None));peer={"plan":{"identity":{}}}
    base=(prev,None,None,r,b,None,op,pg,peer,None,None,h);holder.update(u=u,base=base)
    plan={"base_android_container_id":"cid","base_android_plan_pin":"android","target":{}}
    st={"plan_pin":"4"*64,"approval_pin":"5"*64,"original_connlimit":-1}
    before=(b"h0",b"i0",b"a0");after=(b"h1",b"i1",b"a1")
    opts=SimpleNamespace(source_dir=str(p),review_dir=str(p),approved_plan=st["plan_pin"],approval_ref=st["approval_pin"])
    def context(expected=None):
        log.append(("phase",expected));return a,aq,{},u,base,expected or "ACL_STAGED"
    def change_config(p,path,old,new):log.append(("config",path,old,new))
    def change_acl(p,plan,old,new):log.append(("acl",old,new))
    def shadow(*args):log.append("shadow")
    def record(*args):log.append("applied")
    with patch.object(m,"read_review",return_value=(plan,{})),patch.object(m,"baseline",return_value=(a,aq,u,base,-1)),patch.object(m,"stage",side_effect=lambda *x:log.append("stage")),patch.object(m,"read_state",return_value=(st,plan,before,after)),patch.object(m,"context",side_effect=context),patch.object(m,"account",side_effect=lambda:log.append("account")),patch.object(m,"change_config",side_effect=change_config),patch.object(m,"change_acl",side_effect=change_acl),patch.object(m.review,"verify_candidate_map",side_effect=lambda x:log.append("map")),patch.object(m,"private_shadow",side_effect=shadow),patch.object(m,"write",side_effect=record),patch.object(m,"reverse",side_effect=lambda *x:log.append("rollback")):
        m.apply(opts)
        assert log.index(("drop",a.DROP_BODY,m.guard.DROP_BODY))<log.index(("phase","BASELINE"))<log.index(("config","IDENT",b"i0",b"i1"))<log.index(("config","HBA",b"h0",b"h1"))<log.index(("acl",b"a0",b"a1"))<log.index("reload")<log.index("ALTER ROLE wokker_control_read LOGIN CONNECTION LIMIT 2;")<log.index("shadow")<log.index("applied")
        assert log.count("ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT 0;")==2
        assert ("systemctl","daemon-reload") in log and not any(x==("systemctl","restart") for x in log)
        log.clear()
        with patch.object(m,"private_shadow",side_effect=RuntimeError("test failure")):
            try:m.apply(opts)
            except RuntimeError:pass
            else:raise AssertionError("failure not propagated")
        assert "rollback" in log and "applied" not in log
    log.clear()
    with patch.object(m,"load_android",return_value=a),patch.object(m.review,"ANDROID_CADDY_SHA",m.sha(b"android-caddy")),patch.object(m,"context",side_effect=context),patch.object(m,"clean_shadow",side_effect=lambda *x:log.append("stop-private")),patch.object(m,"change_config",side_effect=change_config),patch.object(m,"change_acl",side_effect=change_acl):
        m.reverse(st,plan,before,after)
    assert log.index("ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT 0;")<log.index("stop-private")<log.index(("acl",b"a1",b"a0"))<log.index(("config","HBA",b"h1",b"h0"))<log.index(("config","IDENT",b"i1",b"i0"))<log.index("reload")<log.index(("drop",m.guard.DROP_BODY,a.DROP_BODY))
    assert "ALTER ROLE wokker_control_read NOLOGIN CONNECTION LIMIT -1;" in log
    print("CONTROL_TRANSITION_SOURCE_PINS_ORDER_FAILURE_ROLLBACK_OK")
