"""Control archive ticket protocol and response projection boundaries."""
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from utils import control_archive_bridge as p
from utils.control_archive_bridge_client import validate_result


def test_default_off_and_conflicting_modes(monkeypatch):
    monkeypatch.delenv(p.CORE,raising=False);monkeypatch.delenv(p.READER,raising=False)
    assert not p.enabled(p.CORE) and not p.enabled(p.READER)
    monkeypatch.setenv(p.CORE,"1");monkeypatch.setenv(p.READER,"1")
    with pytest.raises(RuntimeError):p.enabled(p.CORE)
    with pytest.raises(RuntimeError):p.enabled(p.READER)
    monkeypatch.setenv(p.READER,"0");assert p.enabled(p.CORE)
    monkeypatch.setenv(p.CORE,"yes")
    with pytest.raises(RuntimeError):p.enabled(p.CORE)


def test_one_use_bound_scope_and_epoch(monkeypatch):
    wall=[100];mono=[10]
    monkeypatch.setattr(p.time,"time",lambda:wall[0])
    monkeypatch.setattr(p.time,"monotonic",lambda:mono[0])
    signer=Ed25519PrivateKey.generate()
    reader=p.Challenges(signer.public_key())
    raw=b'{"kind":"guest"}'
    challenge=reader.issue()
    ticket=p.make_ticket(signer,challenge,["own","a"],raw)
    for body,path,method in ((b'{}',p.PATH,"POST"),(raw,p.PATH+"x","POST"),(raw,p.PATH,"GET")):
        with pytest.raises(Exception):reader.consume(ticket,body,path,method)
    assert reader.consume(ticket,raw,p.PATH,"POST")==["own","a"]
    with pytest.raises(Exception):reader.consume(ticket,raw,p.PATH,"POST")
    stale=p.make_ticket(signer,reader.issue(),["network",None],raw)
    with pytest.raises(Exception):p.Challenges(signer.public_key()).consume(stale,raw,p.PATH,"POST")
    wall[0]=105;mono[0]=15
    with pytest.raises(Exception):reader.consume(stale,raw,p.PATH,"POST")
    wrong=p.make_ticket(Ed25519PrivateKey.generate(),reader.issue(),["network",None],raw)
    with pytest.raises(Exception):reader.consume(wrong,raw,p.PATH,"POST")
    with pytest.raises(ValueError):p.scope_for({"control_portal_bound":False},("network","none"))
    assert p.scope_for({"control_portal_bound":True,"restaurant_key":"a"},("own","ordinary"))==["own","a"]


def test_response_has_no_author_or_unknown_fields():
    value={"items":[{"id":"7","restaurant_key":"a","restaurant_name":"A","territory":"T",
                     "kind":"guest","completed_at":"2090-01-02T00:00:00+00:00","score":94.0}],
           "restaurants":[{"key":"a","name":"A","territory":"T"}],"more":False}
    assert validate_result(value,["own","a"])==value
    with pytest.raises(ValueError):validate_result(value,["own","b"])
    with pytest.raises(ValueError):validate_result({**value,"author":"secret"},["network",None])
    with pytest.raises(ValueError):validate_result({**value,"items":[{**value["items"][0],"author":"secret"}]},["network",None])
