from datetime import datetime,timedelta,timezone
import asyncio
import hashlib
from pathlib import Path
import threading
from unittest.mock import Mock,patch
from uuid import uuid4

import pytest

from scripts import vendor_reverse_snapshot_capture as capture
from scripts import vendor_reverse_snapshot_listener as source
from scripts import vendor_reverse_tls_listener as tls_server
from tests.vendor_reverse_snapshot_fixture import certificates,client_context,fingerprint
from utils import vendor_reverse_snapshot as wire,vendor_reverse_snapshot_worker as worker
from utils.vendor_visible_robot import pack_observation
from utils.yandex_collector_contract import MOSCOW


def env(now):
    token="A"*43
    p=worker.PREFIX;o="WOKKER_VENDOR_OBSERVATION_"
    return {p+"ENABLED":"1",p+"RUN_ID":str(uuid4()),p+"IP":"8.8.8.8",
            p+"UNTIL":(now+timedelta(minutes=5)).isoformat(),p+"TOKEN":token,
            p+"SERVER_CA_PEM":"ca",p+"CLIENT_CERT_PEM":"cert",p+"CLIENT_KEY_PEM":"key",
            o+"SEND":"0",o+"ENABLED":"1",o+"SOURCE_ALLOWED":"1",
            o+"GENERATION":str(uuid4()),o+"BINDING":str(uuid4()),o+"MAPPING":str(uuid4()),
            o+"TOKEN_SHA256":hashlib.sha256(token.encode()).hexdigest(),o+"HMAC_KEY":"72"*32}


def test_operational_config_requires_exact_source_and_send_off():
    now=datetime.now(timezone.utc);base=env(now);p=worker.PREFIX
    cfg=worker.config(base,now)
    assert cfg is not None
    assert "secret_digest" not in repr(cfg)
    for k,v in ((p+"ENABLED","0"),("WOKKER_VENDOR_OBSERVATION_SEND","1"),
                ("WOKKER_VENDOR_OBSERVATION_SOURCE_ALLOWED","0"),
                (p+"TOKEN","B"*43),(p+"IP","127.0.0.1"),(p+"IP","169.254.169.254"),
                (p+"IP","https://8.8.8.8"),(p+"UNTIL",now.isoformat()),
                (p+"UNTIL",(now+timedelta(minutes=16)).isoformat()),
                ("WOKKER_VENDOR_REVERSE_TLS_PROBE_ENABLED","1")):
        assert worker.config(dict(base,**{k:v}),now) is None
    assert worker.config({},now) is None
    assert worker.config(dict(base,**{p+"CLIENT_KEY_PEM":"changed"}),now)!=cfg


def test_default_and_consumed_no_network_no_credentials():
    with patch.object(worker,"config",return_value=None),patch.object(worker,"mark_once") as mark,patch.object(worker,"_pull") as pull:
        asyncio.run(worker.run());mark.assert_not_called();pull.assert_not_called()
    now=datetime.now(timezone.utc);cfg=worker.config(env(now),now)
    with patch.object(worker,"config",return_value=cfg),patch.object(worker.asyncio,"sleep"),patch.object(worker,"mark_once",return_value=False),patch.object(worker,"_pull") as pull:
        asyncio.run(worker.run());pull.assert_not_called()


def synthetic(now):
    day=now.astimezone(MOSCOW).date()
    mapping={"fixture0":"Synthetic point 0","fixture1":"Synthetic point 1"}
    raw=[{"order":"Заказ № "+day.strftime("%y%m%d")+"-0000001","address":mapping["fixture0"],
          "day":"Сегодня","rating":3}]
    observation=pack_observation(mapping,raw,len(raw),now,day-timedelta(days=1),day)
    pins=tuple(str(uuid4()) for _ in range(3))
    return mapping,observation,pins


def test_capture_private_immutable_and_listener_rejects_bad_scope(tmp_path):
    now=datetime.now(timezone.utc);mapping,observation,pins=synthetic(now)
    output=tmp_path/"capture";output.mkdir(mode=0o700)
    assert capture.stage(observation,mapping,pins,output,now)==1
    file=output/"snapshot.json"
    assert file.stat().st_mode&0o777==0o600
    raw=source.private_read(file,wire.MAX_BODY)
    assert wire.parse(raw,pins).observation==observation
    with pytest.raises(wire.PullError):capture.stage(observation,mapping,pins,output,now)
    state=tmp_path/"receipt";state.mkdir(mode=0o700)
    for bad in (dict(observation,complete=False),dict(observation,point_scope={"fixture0":mapping["fixture0"]})):
        with pytest.raises(ValueError):
            source.Slot(wire.envelope(pins,bad),pins,mapping,state,now+timedelta(minutes=5),now)
    with pytest.raises(ValueError):
        source.Slot(raw,pins,mapping,state,now+timedelta(minutes=15),now+timedelta(minutes=11))
    with pytest.raises(wire.PullError):
        source.Slot(raw,(str(uuid4()),*pins[1:]),mapping,state,now+timedelta(minutes=5),now)


def test_real_listener_async_worker_roundtrip_restart_and_no_ack_after_drift(tmp_path):
    now=datetime.now(timezone.utc);mapping,observation,pins=synthetic(now)
    body=wire.envelope(pins,observation);state=tmp_path/"receipt";state.mkdir(mode=0o700)
    pki=certificates(tmp_path/"pki")
    def run(slot,accept,authorized):
        with tls_server.Server((wire.HOST,0),tls_server.context(True,pki/"client-ca.crt",pki/"server.crt",pki/"server.key"),
                               wire.HOST,fingerprint(pki)) as server:
            server.RequestHandlerClass=source.Handler;server.slot=slot
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                # The actual public-IP config forbids loopback; inject only
                # the private worker exchange boundary in this isolated test.
                cfg=worker.Config(str(uuid4()),wire.HOST,now+timedelta(minutes=5),pins,b"fixture")
                with patch.object(worker,"PORT",server.server_port):
                    return asyncio.run(worker._pull(cfg,client_context(pki),accept,authorized))
            finally:
                server.shutdown();thread.join(timeout=5)
                assert not thread.is_alive()
    accept=Mock(return_value={"state":"accepted"})
    slot=source.Slot(body,pins,mapping,state,now+timedelta(minutes=5),now)
    # Drift after DB receipt: no ACK on disk; exact authorized repeat can
    # later resolve its existing committed baseline.
    guard=Mock(side_effect=[True,True,False])
    with pytest.raises(wire.PullError,match="ingest_unconfirmed"):
        run(slot,accept,guard)
    assert not slot.acknowledged() and accept.call_count==1
    assert run(source.Slot(body,pins,mapping,state,now+timedelta(minutes=5),now),accept,lambda:True)=="baseline_acknowledged"
    assert (state/"receipt").read_text()==hashlib.sha256(body).hexdigest()
    assert run(source.Slot(body,pins,mapping,state,now+timedelta(minutes=5),now),accept,lambda:True)=="empty"
    assert accept.call_count==2


def _acl(uid,permission,*,group=0,other=0,extra=()):
    import struct
    undefined=0xffffffff
    entries=[(1,permission,undefined),(2,permission,uid),*extra,
             (4,group,undefined),(16,permission,undefined),(32,other,undefined)]
    return struct.pack("<I",2)+b"".join(struct.pack("<HHI",*x) for x in entries)


@pytest.mark.parametrize("directory,permission,mode",[(True,5,0o550),(False,4,0o440)])
def test_systemd_root_named_uid_acl_exact_and_no_group(directory,permission,mode,monkeypatch):
    import stat
    from types import SimpleNamespace
    uid=997
    metadata=SimpleNamespace(st_mode=(stat.S_IFDIR if directory else stat.S_IFREG)|mode,st_uid=0,st_gid=0)
    monkeypatch.setattr(source,"os",SimpleNamespace(fstat=lambda fd:metadata,getxattr=lambda fd,name:_acl(uid,permission)))
    assert source._credential_acl(123,uid,directory) is metadata
    for raw in (_acl(uid+1,permission),_acl(uid,permission,group=permission),
                _acl(uid,permission,other=permission),
                _acl(uid,permission,extra=((2,permission,uid+1),)),
                _acl(uid,permission,extra=((8,permission,123),)),
                b"",_acl(uid,permission)[:-1]):
        monkeypatch.setattr(source.os,"getxattr",lambda fd,name,raw=raw:raw)
        with pytest.raises(wire.PullError):source._credential_acl(123,uid,directory)
    monkeypatch.setattr(source.os,"getxattr",Mock(side_effect=OSError("no ACL")))
    with pytest.raises(OSError):source._credential_acl(123,uid,directory)
    monkeypatch.setattr(source.os,"getxattr",lambda fd,name:_acl(uid,permission))
    for changes in ({"st_uid":uid+1},{"st_gid":1},{"st_mode":metadata.st_mode|0o001},
                    {"st_mode":metadata.st_mode|0o020},{"st_mode":stat.S_IFLNK|mode}):
        with patch.object(source.os,"fstat",return_value=SimpleNamespace(**(vars(metadata)|changes))):
            with pytest.raises(wire.PullError):source._credential_acl(123,uid,directory)


def test_systemd_owned_private_fallback_requires_readonly_mount(monkeypatch):
    import os,stat
    from types import SimpleNamespace
    meta=SimpleNamespace(st_mode=stat.S_IFREG|0o400,st_uid=997,st_gid=987)
    monkeypatch.setattr(source,"os",SimpleNamespace(fstat=lambda fd:meta,ST_RDONLY=os.ST_RDONLY,
        fstatvfs=lambda fd:SimpleNamespace(f_flag=os.ST_RDONLY)))
    assert source._credential_acl(123,997,False) is meta
    monkeypatch.setattr(source.os,"fstatvfs",lambda fd:SimpleNamespace(f_flag=0))
    with pytest.raises(wire.PullError):source._credential_acl(123,997,False)


def test_systemd_reader_exact_context_and_names(monkeypatch,tmp_path):
    from types import SimpleNamespace
    uid=997
    fake_env={}
    monkeypatch.setattr(source,"os",SimpleNamespace(geteuid=lambda:uid,getegid=lambda:987,environ=fake_env))
    monkeypatch.setattr(source,"pwd",SimpleNamespace(getpwnam=lambda n:SimpleNamespace(pw_uid=uid,pw_gid=987)))
    paths={n:source.CREDENTIAL_DIRECTORY/n for n in source.CREDENTIAL_NAMES}
    fake_env["CREDENTIALS_DIRECTORY"]=str(source.CREDENTIAL_DIRECTORY)
    assert source.SystemdCredentials(paths).uid==uid
    for wrong in (dict(paths,fingerprint=tmp_path/"fingerprint"),
                  dict(paths,fingerprint=source.CREDENTIAL_DIRECTORY/"../fingerprint"),
                  dict(paths,extra=source.CREDENTIAL_DIRECTORY/"extra")):
        with pytest.raises(wire.PullError):source.SystemdCredentials(wrong)
    fake_env["CREDENTIALS_DIRECTORY"]=str(tmp_path)
    with pytest.raises(wire.PullError):source.SystemdCredentials(paths)
    fake_env["CREDENTIALS_DIRECTORY"]=str(source.CREDENTIAL_DIRECTORY)
    monkeypatch.setattr(source.os,"geteuid",lambda:0)
    with pytest.raises(wire.PullError):source.SystemdCredentials(paths)


def test_generic_private_reader_still_rejects_group_and_symlink(tmp_path):
    p=tmp_path/"receipt";p.write_bytes(b"fixture")
    p.chmod(0o600)
    assert source.private_read(p,16)==b"fixture"
    p.chmod(0o440)
    with pytest.raises(wire.PullError):source.private_read(p,16)
    p.chmod(0o600)
    link=tmp_path/"link";link.symlink_to(p)
    with pytest.raises(OSError):source.private_read(link,16)


def test_prior_issue_exact_35_real_mtls_framing_and_safe_diagnostics(tmp_path,monkeypatch,capsys):
    import os
    from types import SimpleNamespace
    from cryptography import x509
    from utils import vendor_prior_day_source as prior_source, vendor_prior_day_proof as prior
    from scripts import vendor_periodic_listener as periodic_listener
    pki=certificates(tmp_path/"prior-pki")
    pem=(pki/"client.crt").read_text();key=(pki/"client.key").read_text()
    cert=x509.load_pem_x509_certificate(pem.encode("ascii"))
    now=cert.not_valid_before_utc+timedelta(minutes=3)
    if (now+timedelta(minutes=25)).astimezone(MOSCOW).date()!=now.astimezone(MOSCOW).date():
        now+=timedelta(minutes=30)
    assert now+timedelta(minutes=25)<cert.not_valid_after_utc
    pins=tuple(str(uuid4()) for _ in range(3));base=(pins,now+timedelta(hours=1),True,b"b"*32)
    grant=(str(uuid4()),now-timedelta(minutes=2),now+timedelta(minutes=25),b"g"*32)
    mapping={"one":"point-one","two":"point-two"};routes={x:str(uuid4()) for x in mapping}
    owner="a"*64;route="c"*64;pin=fingerprint(pki)
    policy=dict(version=prior_source.VERSION,provider_allows_prior_day_comment_transfer=True,
        owner=owner,route_sha256=route,base_grant_sha256=base[3].hex(),grant_sha256=grant[3].hex(),
        pins=list(pins),epoch=grant[0],not_before=(now-timedelta(minutes=1)).isoformat(),
        until=(now+timedelta(minutes=20)).isoformat(),client_fingerprint=pin,routes=routes,max_items=35)
    policy_raw=wire.encode(policy)
    selected=[]
    for i in range(35):
        point=("one","two")[i%2]
        selected.append(wire.encode(dict(version=prior.VERSION,receipt=str(uuid4()),owner=owner,
            route_sha256=route,base_grant_sha256=base[3].hex(),grant_sha256=grant[3].hex(),
            epoch=grant[0],pins=list(pins),not_before=now.isoformat(),
            until=(now+timedelta(minutes=15)).isoformat(),item=dict(restaurant_key=point,source_key=mapping[point],
            visible_order_number="260127-%07d"%(i+1),display_group_day=(now.astimezone(MOSCOW).date()-timedelta(days=1)).isoformat(),
            rating=3,kind="restaurant_feedback",binding_revision=routes[point],
            observation_hash="%064x"%(i+1),origin_receipt_sha256="%064x"%(i+100)))))
    signed=prior_source.sign(tuple(selected),pem,key)
    content=wire.encode(wire.decode(signed)["content"])
    expected=wire.encode(dict(state="installed",scope_sha256=hashlib.sha256(policy_raw+content).hexdigest(),count=35))
    mailbox=tmp_path/"prior-mailbox";mailbox.mkdir(mode=0o750)
    # Ephemeral test directory substitutes only inaccessible systemd account
    # paths. The actual verify, signed POST, publish and read code still runs.
    monkeypatch.setattr(prior_source,"_policy",lambda group:policy_raw)
    monkeypatch.setattr(prior_source,"_mailbox",lambda group:(os.open(mailbox,os.O_RDONLY|os.O_DIRECTORY),os.geteuid()))
    monkeypatch.setenv(prior_source.FLAG,"1")
    monkeypatch.setenv(prior.FLAG,"1")
    slot=SimpleNamespace(install_prior=lambda body,peer_pin:prior_source.install(os.getegid(),mapping,base,grant,now,body,peer_pin))
    with tls_server.Server((wire.HOST,0),tls_server.context(True,pki/"client-ca.crt",pki/"server.crt",pki/"server.key"),
                          wire.HOST,pin) as server:
        server.RequestHandlerClass=periodic_listener.Handler;server.slot=slot
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def issue(body):
            return asyncio.run(worker._exchange(wire.HOST,server.server_port,client_context(pki),"POST",prior_source.POST_PATH,body,max_body=256))
        try:
            assert issue(signed)==expected
            assert (mailbox/prior_source.REQUEST).read_bytes()==signed
            assert issue(prior_source.sign(tuple(selected),pem,key))==expected
            assert (mailbox/prior_source.REQUEST).read_bytes()==signed
            # Invalid sign/manifest content is rejected without replacing the file.
            broken=wire.decode(signed);broken["content"]["manifests"][0]["item"]["rating"]=1
            with pytest.raises(wire.PullError,match="invalid_response"):issue(wire.encode(broken))
            assert capsys.readouterr().out=="VENDOR_PRIOR_ISSUE_HTTP reason=http_409\n"
            monkeypatch.setenv(prior_source.FLAG,"0")
            with pytest.raises(wire.PullError,match="invalid_response"):issue(signed)
            assert capsys.readouterr().out=="VENDOR_PRIOR_ISSUE_HTTP reason=http_403\n"
            assert (mailbox/prior_source.REQUEST).read_bytes()==signed
        finally:
            server.shutdown();thread.join(timeout=5)


def test_prior_issue_owner_phase_diagnostics_without_sensitive_payload(monkeypatch,capsys):
    from types import SimpleNamespace
    from utils import vendor_prior_day_actions as actions, vendor_observation_transport as obs
    stamp=datetime.now(timezone.utc)
    def reject(*args):raise obs.Reject
    monkeypatch.setattr(actions,"issue_scope",reject)
    with pytest.raises(obs.Reject):actions.install_scope("secret-session",7,"private-id",stamp)
    assert capsys.readouterr().out=="VENDOR_PRIOR_ISSUE_STOP phase=prepare reason=guard_rejected\n"
    policy=wire.encode({"until":stamp.isoformat()})
    request=wire.encode({"content":{"manifests":[{"synthetic":"private-input"}]}})
    monkeypatch.setattr(actions,"issue_scope",lambda *args:(policy,request))
    monkeypatch.setattr(actions.receiver,"context",lambda stamp:(SimpleNamespace(address=wire.HOST),None,None))
    monkeypatch.setattr(actions.periodic,"client_context",lambda *args:object())
    async def fail(*args,**kw):raise wire.PullError("secret-test-error")
    monkeypatch.setattr(actions.peer,"_exchange",fail)
    with pytest.raises(wire.PullError):actions.install_scope("secret-session",7,"private-id",stamp)
    assert capsys.readouterr().out=="VENDOR_PRIOR_ISSUE_STOP phase=post reason=wire_response\n"
