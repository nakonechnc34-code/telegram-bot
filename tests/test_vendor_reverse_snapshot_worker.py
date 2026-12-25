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
