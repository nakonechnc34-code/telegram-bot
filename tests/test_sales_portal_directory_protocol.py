import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from utils import sales_portal_directory_bridge as p
from utils.sales_portal_directory_client import validate_result

def test_exact_scope_replay_epoch_expiry(monkeypatch):
    stamp=[100]
    mono=[10]
    monkeypatch.setattr(p.time,"time",lambda:stamp[0])
    monkeypatch.setattr(p.time,"monotonic",lambda:mono[0])
    signer=Ed25519PrivateKey.generate()
    c=p.Challenges(signer.public_key())
    raw=b'{"directory_only":true}'
    ticket=p.make_ticket(signer,c.issue(),["a"],raw)
    for wrong,method,path in ((b'{}',"POST",p.PATH),(raw,"GET",p.PATH),(raw,"POST",p.PATH+"?x")):
        with pytest.raises(Exception):c.consume(ticket,wrong,path,method)
    assert c.consume(ticket,raw,p.PATH,"POST")==["a"]
    with pytest.raises(Exception):c.consume(ticket,raw,p.PATH,"POST")
    old=p.make_ticket(signer,c.issue(),["a"],raw)
    with pytest.raises(Exception):p.Challenges(signer.public_key()).consume(old,raw,p.PATH,"POST")
    stamp[0]=105;mono[0]=15
    with pytest.raises(Exception):c.consume(old,raw,p.PATH,"POST")
    forged=p.make_ticket(Ed25519PrivateKey.generate(),c.issue(),["a"],raw)
    with pytest.raises(Exception):c.consume(forged,raw,p.PATH,"POST")
    for scope in (None,["a","a"],["a\x00"],["a"]*101,["A"*151],["x"*150+str(i) for i in range(20)]):
        with pytest.raises(Exception):p.make_ticket(signer,c.issue(),scope,raw)

def test_result_scope_and_default_off(monkeypatch):
    monkeypatch.delenv(p.CORE,raising=False);monkeypatch.delenv(p.READER,raising=False)
    assert not p.enabled(p.CORE) and not p.enabled(p.READER)
    monkeypatch.setenv(p.CORE,"1");monkeypatch.setenv(p.READER,"1")
    with pytest.raises(RuntimeError):p.enabled(p.CORE)
    with pytest.raises(RuntimeError):p.enabled(p.READER)
    monkeypatch.setenv(p.READER,"0");assert p.enabled(p.CORE)
    item={"key":"a","name":"A","address":None,"territory_manager_id":None,"territory_manager_name":None}
    assert validate_result({"success":True,"data":[item]},["a"])["data"]==[item]
    for obj,scope in (({"success":True,"data":[item]},["b"]),({"success":True,"data":[]},["a"]),
                      ({"success":True,"data":[item,item]},["a","b"]),
                      ({"success":True,"data":[{**item,"password":"secret"}]},["a"])):
        with pytest.raises(ValueError):validate_result(obj,scope)
