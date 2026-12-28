"""Loopback mTLS + durable one-use receipt with #745 exact codec."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from hashlib import sha256
import sqlite3

import pytest

from tests.test_vendor_prior_day_proof import scene, raw, build
from tests.vendor_reverse_snapshot_fixture import certificates, client_context, fingerprint, serve, Source
from tests.vendor_prior_day_transport_fixture import pack, unpack, ProofClient, ReceiptLedger, consume
from utils import vendor_periodic_stage as stage, vendor_prior_day_proof as prior, vendor_reverse_snapshot as wire


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return certificates(tmp_path_factory.mktemp("prior-proof-pki"))


@pytest.fixture
def ready(scene,tmp_path):
    manifest,before,after=raw(scene)
    bundle=pack(before,after,build(scene))
    authority={k:v for k,v in scene[5].items() if k!="stamp"}
    authority.update(stable_key=scene[6],expected_manifest_sha256=sha256(manifest).hexdigest())
    ledger=ReceiptLedger(tmp_path/"proof.sqlite")
    source=Source(tmp_path/"source.sqlite",bundle)
    return manifest,bundle,authority,ledger,source,scene[5]["stamp"]


def read(pki,server,pin=None,ca="server-ca",leaf="client"):
    return ProofClient(server.server_port,client_context(pki,ca,leaf),
                       fingerprint(pki,"server") if pin is None else pin)


def test_one_use_receipt_and_source_never_acked(pki,ready):
    m,b,a,ledger,source,now=ready
    with serve(pki,source) as server:
        client=read(pki,server)
        result=consume(client,ledger,m,lambda:a,lambda:now)
        assert result["state"]=="proof_consumed"
        assert set(result)=={"state","proof_sha256"}
        assert ledger.count()==1 and server.gets==1 and server.acks==0
        assert not source.acknowledged()
        with pytest.raises(wire.PullError,match="proof_already_consumed"):
            consume(client,ReceiptLedger(ledger.path),m,lambda:a,lambda:now)
        assert server.gets==2 and server.acks==0
        # The receipt never persists raw comments or order numbers.
        with sqlite3.connect(ledger.path) as db:
            columns=[r[1] for r in db.execute("PRAGMA table_info(fixture_prior_receipt)")]
            assert set(columns)=={"receipt_id","manifest_sha","proof_sha","observation_hash",
                                 "origin_sha","before_sha","after_sha"}
        with pytest.raises(wire.PullError,match="no_ack"):
            client.acknowledge("0"*64)


@pytest.mark.parametrize("ca,leaf,server_pin",[
    ("other-ca","client",None),("server-ca",None,None),
    ("server-ca","other",None),("server-ca","client","0"*64),
])
def test_mutual_pins_block_before_body(pki,ready,ca,leaf,server_pin):
    m,b,a,l,s,n=ready
    with serve(pki,s) as server:
        with pytest.raises(wire.PullError):
            consume(read(pki,server,server_pin,ca,leaf),l,m,lambda:a,lambda:n)
        assert l.count()==0 and server.gets==server.acks==0


def test_before_and_after_authority(pki,ready):
    m,b,a,l,s,n=ready
    with serve(pki,s) as server:
        calls=0
        def authority():
            nonlocal calls
            calls+=1
            if calls>=3:return dict(a,route="f"*64)
            return a
        with pytest.raises(wire.PullError,match="authority_changed"):
            consume(read(pki,server),l,m,authority,lambda:n)
        assert server.gets==1 and server.acks==0 and l.count()==0


def test_revocation_after_insert_rolls_back(pki,ready):
    m,b,a,l,s,n=ready
    with serve(pki,s) as server:
        calls=0
        def authority():
            nonlocal calls
            calls+=1
            if calls>=5:return dict(a,route="f"*64)
            return a
        with pytest.raises(wire.PullError,match="authority_changed"):
            consume(read(pki,server),l,m,authority,lambda:n)
        assert calls==5 and l.count()==0 and server.acks==0


def test_lease_expiration_preconnect_and_postfetch(pki,ready):
    m,b,a,l,s,n=ready
    with serve(pki,s) as server:
        with pytest.raises(stage.Stop):
            consume(read(pki,server),l,m,lambda:a,lambda:n+timedelta(minutes=2))
        assert server.gets==0 and l.count()==0
        times=iter([n,n+timedelta(minutes=2)])
        with pytest.raises(stage.Stop):
            consume(read(pki,server),l,m,lambda:a,lambda:next(times))
        assert server.gets==1 and server.acks==0 and l.count()==0


def test_expiration_after_insert_rolls_back(pki,ready):
    m,b,a,l,s,n=ready
    with serve(pki,s) as server:
        times=iter([n,n,n,n+timedelta(minutes=2)])
        with pytest.raises(stage.Stop):
            consume(read(pki,server),l,m,lambda:a,lambda:next(times))
        assert l.count()==0 and server.acks==0


def test_wrong_origin_changes_immutable_manifest(pki,ready):
    m,b,a,l,s,n=ready
    modified=wire.decode(m)
    modified["item"]["origin_receipt_sha256"]="f"*64
    with serve(pki,s) as server:
        with pytest.raises(wire.PullError,match="manifest_changed"):
            consume(read(pki,server),l,wire.encode(modified),lambda:a,lambda:n)
        assert server.gets==0 and l.count()==0


def test_tampered_snapshot_or_proof(pki,ready,tmp_path):
    m,b,a,l,s,n=ready
    original=wire.decode(b)
    bodies=[]
    x=deepcopy(original);x["before"]["observation"]["rows"][0]["rating"]=4;bodies.append(wire.encode(x))
    x=deepcopy(original);x["proof"]["manifest_sha256"]="f"*64;bodies.append(wire.encode(x))
    x=deepcopy(original);x["after"]["binding"]="00000000-0000-4000-8000-000000000099";bodies.append(wire.encode(x))
    bodies.extend([b+b" ",b'{"version":"bad"}'])
    for i,body in enumerate(bodies):
        with serve(pki,Source(tmp_path/f"bad-{i}.sqlite",body)) as server:
            with pytest.raises((wire.PullError,stage.Stop)):
                consume(read(pki,server),l,m,lambda:a,lambda:n)
            assert l.count()==0 and server.acks==0


def test_one_receipt_two_concurrent_readers(pki,ready):
    m,b,a,l,s,n=ready
    with serve(pki,s) as server:
        def run():
            try:return consume(read(pki,server),ReceiptLedger(l.path),m,lambda:a,lambda:n)["state"]
            except wire.PullError as e:return str(e)
        with ThreadPoolExecutor(max_workers=2) as ex:results=list(ex.map(lambda _:run(),range(2)))
        assert sorted(results)==["proof_already_consumed","proof_consumed"]
        assert l.count()==1 and server.acks==0


def test_disabled_and_invalid_authority_never_connect(pki,ready,monkeypatch):
    m,b,a,l,s,n=ready
    with serve(pki,s) as server:
        with pytest.raises(wire.PullError,match="invalid_authority"):
            consume(read(pki,server),l,m,lambda:{},lambda:n)
        monkeypatch.delenv(prior.FLAG)
        assert consume(read(pki,server),l,m,lambda:a,lambda:n)=={"state":"disabled"}
        assert server.gets==server.acks==0 and l.count()==0


def test_pack_roundtrip_and_bounds(ready):
    _,bundle,*_=ready
    assert pack(*unpack(bundle))==bundle
    with pytest.raises(wire.PullError):unpack(bundle+b" ")

def test_fresh_receipt_cannot_replay_same_observation(pki,scene,tmp_path):
    m,b,a=raw(scene)
    auth={k:v for k,v in scene[5].items() if k!="stamp"}
    auth.update(stable_key=scene[6],expected_manifest_sha256=sha256(m).hexdigest())
    ledger=ReceiptLedger(tmp_path/"receiver.sqlite")
    with serve(pki,Source(tmp_path/"old.sqlite",pack(b,a,build(scene)))) as server:
        assert consume(read(pki,server),ledger,m,lambda:auth,lambda:scene[5]["stamp"])["state"]=="proof_consumed"
    scene[0]["receipt"]="00000000-0000-4000-8000-000000000077"
    fresh,b,a=raw(scene)
    auth["expected_manifest_sha256"]=sha256(fresh).hexdigest()
    with serve(pki,Source(tmp_path/"fresh.sqlite",pack(b,a,build(scene)))) as server:
        with pytest.raises(wire.PullError,match="proof_already_consumed"):
            consume(read(pki,server),ledger,fresh,lambda:auth,lambda:scene[5]["stamp"])
        assert server.acks==0 and ledger.count()==1


@pytest.mark.parametrize("kind",["duplicate_length","trailing","short","chunked"])
def test_strict_http_framing(pki,ready,kind):
    from tests.vendor_reverse_snapshot_fixture import Handler
    m,b,a,l,s,n=ready
    class Bad(Handler):
        def do_GET(self):
            if not self.permitted():return
            self.server.gets+=1
            header=[b"HTTP/1.1 200 OK",b"Content-Type: application/json",
                    b"Content-Length: "+str(len(b)).encode(),b"Connection: close"]
            if kind=="duplicate_length":header.append(b"Content-Length: "+str(len(b)).encode())
            if kind=="chunked":header.append(b"Transfer-Encoding: chunked")
            body=b+b"x" if kind=="trailing" else b[:-1] if kind=="short" else b
            self.wfile.write(b"\r\n".join(header)+b"\r\n\r\n"+body)
            self.close_connection=True
    with serve(pki,s) as server:
        server.RequestHandlerClass=Bad
        with pytest.raises(wire.PullError,match="invalid_response"):
            consume(read(pki,server),l,m,lambda:a,lambda:n)
        assert l.count()==0 and server.acks==0
