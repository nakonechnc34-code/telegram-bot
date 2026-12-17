import hashlib
import pytest

from routes import wokker_native_manual_news_pilot as pilot
from utils import wokker_manual_news_pilot_once as command


def env():
    return {**{key:"1" for key in pilot._REQUIRED},
        "WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_LOGIN":"dem01",
        "WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_NEWS_ID":"7",
        "WOKKER_NATIVE_ANDROID_MANUAL_NEWS_PILOT_TITLE_SHA256":"a"*64,
        "WOKKER_FCM_PROJECT_ID":"wokker-test-project",
        "WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS":"dem01",
        "WOKKER_NATIVE_ANDROID_ALL_STAFF":"1",
        "WOKKER_NATIVE_ANDROID_UPDATE_ALL_STAFF":"1",
    }


def test_scope_excludes_global_work_modes_and_other_accounts():
    data=env()
    s=pilot.scope_from_env(data)
    assert s.news_id==7 and s.login=="dem01"
    assert pilot.scope_from_env({}) is None
    for name in ("WOKKER_WORK_PUSH_ENABLED","WOKKER_NOTIFICATION_OUTBOX_NEWS",
                 "WOKKER_NOTIFICATION_OUTBOX_MEDBOOKS","WOKKER_NOTIFICATION_OUTBOX_SCHEDULE"):
        assert pilot.scope_from_env(dict(data,**{name:"1"})) is None
    assert pilot.scope_from_env(dict(data,WOKKER_NATIVE_ANDROID_UPDATE_PUSH_LOGINS="dem01,dem02")) is None
    assert pilot.can_open(s,{"login":"dem01","is_super_admin":True})
    assert not pilot.can_open(s,{"login":"dem02","is_super_admin":True})
    assert not pilot.can_open(s,{"login":"dem01","is_super_admin":True,"is_fired":True})
    assert not pilot.can_open(s,{"login":"dem01","is_super_admin":True,"position":"Тайный  гость"})
    assert "dem01" not in repr(s) and "project" not in repr(s)


def test_no_credential_use_on_dry_run_and_exact_single_send():
    scope=pilot.scope_from_env(env())
    device=pilot.Device(41,"session-secret","b"*64,"fcmtoken-secret")
    calls=[]
    def lookup(_scope, **kwargs):
        calls.append("reserve" if kwargs else "read")
        return device,pilot.BASE if kwargs else None
    def read_notice(s,key,uid,receipt):
        assert (s,key,uid,receipt)==(scope,device.session,41,pilot.BASE)
        calls.append("recheck")
        return {"notice":str(receipt),"target":"news","title":"synthetic"}
    def make_sender(project, access):
        assert project==scope.project and access()=="synthetic ephemeral"
        return lambda token,data:calls.append((token,data))
    def forbidden():
        pytest.fail("dry run did not stay offline")
    params=dict(current=lambda:scope,lookup=lookup,read_notice=read_notice,make_sender=make_sender)
    assert command.execute(scope,False,get_access_token=forbidden,**params)=="dry_run_ready"
    assert calls==["read"]
    calls.clear()
    assert command.execute(scope,True,get_access_token=lambda:"synthetic ephemeral",**params)=="provider_accepted_not_delivery_proof"
    assert calls==["read","reserve","recheck",(device.token,{"kind":"work_event"})]
    calls.clear()
    params["read_notice"]=lambda *_:None
    with pytest.raises(pilot.PilotBlocked,match="receipt_no_longer_authorized"):
        command.execute(scope,True,get_access_token=lambda:"synthetic ephemeral",**params)
    assert calls==["read","reserve"]


def test_invalid_command_never_prints_supplied_values(capsys):
    assert command.main(["--wrong","private-value-must-not-be-echoed"])==2
    captured=capsys.readouterr()
    assert captured.out=="manual_news_pilot:invalid_arguments\n"
    assert not captured.err
