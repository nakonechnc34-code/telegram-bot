from unittest.mock import Mock
from uuid import uuid4

import pytest

from tests.vendor_reverse_snapshot_fixture import certificates, client_context, serve, Source
from utils import vendor_reverse_snapshot as wire


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return certificates(tmp_path_factory.mktemp("reverse-pki"))


@pytest.fixture
def fixture_batch(tmp_path):
    pins=tuple(str(uuid4()) for _ in range(3))
    observation={"test_fixture":True}
    body=wire.envelope(pins,observation)
    return pins,observation,body,Source(tmp_path/"receipt.sqlite",body)


def test_pull_off_without_config_never_connects():
    accept=Mock()
    assert wire.pull_once(None,None,accept)=={"state":"disabled"}
    accept.assert_not_called()


def test_only_committed_receipt_and_digest_acked(pki,fixture_batch):
    pins,observation,body,source=fixture_batch
    accept=Mock(return_value={"state":"accepted"})
    with serve(pki,source) as server:
        client=wire.FixtureClient(server.server_port,client_context(pki))
        assert wire.pull_once(client,pins,accept)=={"state":"accepted"}
        assert source.acknowledged() and server.acks==1
        accept.assert_called_once_with(observation,pins)
        assert wire.pull_once(client,pins,accept)=={"state":"empty"}
        accept.assert_called_once()


def test_wrong_digest_never_acknowledges(pki,fixture_batch):
    pins,observation,body,source=fixture_batch
    with serve(pki,source) as server:
        client=wire.FixtureClient(server.server_port,client_context(pki))
        with pytest.raises(wire.PullError):
            client.acknowledge("0"*64)
        assert not source.acknowledged() and server.acks==0


@pytest.mark.parametrize("ca,leaf,pinned",[
    ("other-ca","client","client"),("server-ca",None,"client"),
    ("server-ca","other","client"),("server-ca","expired","expired"),
])
def test_untrusted_or_expired_certificate_never_reaches_receiver(pki,fixture_batch,ca,leaf,pinned):
    pins,observation,body,source=fixture_batch
    accept=Mock()
    with serve(pki,source,pinned=pinned) as server:
        client=wire.FixtureClient(server.server_port,client_context(pki,ca,leaf))
        with pytest.raises(wire.PullError):
            wire.pull_once(client,pins,accept)
        accept.assert_not_called()
        assert server.gets==server.acks==0 and not source.acknowledged()


def test_wrong_pin_or_invalid_wire_never_reaches_receiver(pki,fixture_batch,tmp_path):
    pins,observation,body,source=fixture_batch
    accept=Mock()
    with serve(pki,source) as server:
        client=wire.FixtureClient(server.server_port,client_context(pki))
        for index in range(3):
            wrong=list(pins)
            wrong[index]=str(uuid4())
            with pytest.raises(wire.PullError,match="pin_mismatch"):
                wire.pull_once(client,tuple(wrong),accept)
        assert not source.acknowledged()
    for i,invalid in enumerate((body+b" ",body.replace(b'"binding":',b'"binding":null,"binding":'),
                                b'{"value":NaN}',b"x"*(wire.MAX_BODY+1))):
        other=Source(tmp_path/f"invalid{i}.sqlite",invalid)
        with serve(pki,other) as server:
            client=wire.FixtureClient(server.server_port,client_context(pki))
            with pytest.raises(wire.PullError):
                wire.pull_once(client,pins,accept)
            assert not other.acknowledged()
    accept.assert_not_called()


@pytest.mark.parametrize("failure",["exception","unknown_result"])
def test_failed_ingest_cannot_ack(pki,fixture_batch,failure):
    pins,observation,body,source=fixture_batch
    accept=(Mock(side_effect=RuntimeError("private")) if failure=="exception" else Mock(return_value={"state":"unknown"}))
    with serve(pki,source) as server:
        client=wire.FixtureClient(server.server_port,client_context(pki))
        with pytest.raises(wire.PullError,match="ingest_unconfirmed"):
            wire.pull_once(client,pins,accept)
        assert not source.acknowledged()


def test_lost_ack_response_after_commit_source_restart_empty(pki,fixture_batch):
    pins,observation,body,source=fixture_batch
    accept=Mock(return_value={"state":"accepted"})
    with serve(pki,source) as server:
        server.drop_after_ack=True
        client=wire.FixtureClient(server.server_port,client_context(pki))
        with pytest.raises(wire.PullError):
            wire.pull_once(client,pins,accept)
    assert source.acknowledged()
    with serve(pki,Source(source.path,body)) as restarted:
        client=wire.FixtureClient(restarted.server_port,client_context(pki))
        assert wire.pull_once(client,pins,accept)=={"state":"empty"}
    accept.assert_called_once()


def test_source_ack_not_reused_for_another_snapshot(pki,fixture_batch):
    pins,observation,body,source=fixture_batch
    with serve(pki,source) as server:
        client=wire.FixtureClient(server.server_port,client_context(pki))
        wire.pull_once(client,pins,lambda *_:{"state":"accepted"})
    with pytest.raises(wire.PullError):
        Source(source.path,wire.envelope(pins,{"test_fixture":"changed"}))
