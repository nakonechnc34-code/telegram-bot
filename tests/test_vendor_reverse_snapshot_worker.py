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
    monkeypatch.setattr(source.os,"fstat",lambda fd:metadata)
    monkeypatch.setattr(source.os,"getxattr",lambda fd,name:_acl(uid,permission))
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
    monkeypatch.setattr(source.os,"fstat",lambda fd:meta)
    monkeypatch.setattr(source.os,"fstatvfs",lambda fd:SimpleNamespace(f_flag=os.ST_RDONLY))
    assert source._credential_acl(123,997,False) is meta
    monkeypatch.setattr(source.os,"fstatvfs",lambda fd:SimpleNamespace(f_flag=0))
    with pytest.raises(wire.PullError):source._credential_acl(123,997,False)


def test_systemd_reader_exact_context_and_names(monkeypatch,tmp_path):
    from types import SimpleNamespace
    uid=997
    monkeypatch.setattr(source.os,"geteuid",lambda:uid)
    monkeypatch.setattr(source.os,"getegid",lambda:987)
    monkeypatch.setattr(source.pwd,"getpwnam",lambda n:SimpleNamespace(pw_uid=uid,pw_gid=987))
    paths={n:source.CREDENTIAL_DIRECTORY/n for n in source.CREDENTIAL_NAMES}
    monkeypatch.setenv("CREDENTIALS_DIRECTORY",str(source.CREDENTIAL_DIRECTORY))
    assert source.SystemdCredentials(paths).uid==uid
    for wrong in (dict(paths,fingerprint=tmp_path/"fingerprint"),
                  dict(paths,fingerprint=source.CREDENTIAL_DIRECTORY/"../fingerprint"),
                  dict(paths,extra=source.CREDENTIAL_DIRECTORY/"extra")):
        with pytest.raises(wire.PullError):source.SystemdCredentials(wrong)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY",str(tmp_path))
    with pytest.raises(wire.PullError):source.SystemdCredentials(paths)
    monkeypatch.setenv("CREDENTIALS_DIRECTORY",str(source.CREDENTIAL_DIRECTORY))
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
