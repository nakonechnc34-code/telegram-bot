"""Synthetic only. Request-bound one-use Sales authorization assertion.

Core alone signs after the existing browser session and scope checks. Reader
accepts assertions only for its own ephemeral process epoch and outstanding
challenge; no browser cookies, raw sessions or customer data cross this lane.
Production needs private Unix socket/mTLS and independently controlled keys.
"""
import base64
import hashlib
import json
import re
import secrets
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

DOMAIN=b"wokker-fixture-portal-sales-read-v1\x00"
PATH="/api/sales/restaurants"
TTL=5
KEYS={"epoch","nonce","subject","role","scope","method","path","body_sha256","issued","expires"}


def encode(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_-]+",value):
        raise ValueError()
    raw=base64.b64decode(value+"="*((-len(value))%4),altchars=b"-_",validate=True)
    if encode(raw)!=value:
        raise ValueError()
    return raw


def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode("utf-8")


def assertion(private,challenge,subject,role,scope,raw,now=None):
    now=int(time.time()) if now is None else now
    payload={"epoch":challenge["epoch"],"nonce":challenge["nonce"],"subject":subject,"role":role,
             "scope":scope,"method":"POST","path":PATH,"body_sha256":hashlib.sha256(raw).hexdigest(),
             "issued":now,"expires":now+TTL}
    data=canonical(payload)
    return encode(data)+"."+encode(private.sign(DOMAIN+data))


class Challenges:
    def __init__(self, public, *, now=time.time, monotonic=time.monotonic):
        self.public=public
        self.epoch=secrets.token_urlsafe(24)
        self.pending={}
        self.now=now
        self.monotonic=monotonic

    def issue(self):
        stamp=self.monotonic()
        self.pending={k:v for k,v in self.pending.items() if v>stamp}
        if len(self.pending)>=64:
            raise ValueError()
        nonce=secrets.token_urlsafe(24)
        self.pending[nonce]=stamp+TTL
        return {"epoch":self.epoch,"nonce":nonce}

    def consume(self,proof,raw,method,path):
        if not isinstance(proof,str) or len(proof)>16384 or proof.count(".")!=1:
            raise ValueError()
        a,b=proof.split(".")
        data,sig=decode(a),decode(b)
        self.public.verify(sig,DOMAIN+data)
        obj=json.loads(data)
        if not isinstance(obj,dict) or set(obj)!=KEYS or canonical(obj)!=data:
            raise ValueError()
        now=int(self.now())
        scope=obj["scope"]
        if (obj["epoch"]!=self.epoch or obj["method"]!=method or method!="POST" or obj["path"]!=path or path!=PATH
            or obj["body_sha256"]!=hashlib.sha256(raw).hexdigest()
            or type(obj["subject"]) is not int or obj["subject"]<=0
            or obj["role"] not in ("owner","territory","network")
            or type(scope) is not list or len(scope)>100
            or any(type(k) is not str or not 1<=len(k)<=150 or not k.isprintable() for k in scope)
            or len(set(scope))!=len(scope)
            or type(obj["issued"]) is not int or type(obj["expires"]) is not int
            or obj["expires"]-obj["issued"]!=TTL or not obj["issued"]<=now<obj["expires"]
            or type(obj["nonce"]) is not str or self.pending.get(obj["nonce"],0)<=self.monotonic()):
            raise ValueError()
        # No await between validation and removal: exactly one consume per
        # reader instance before accessing the database. Restart changes epoch.
        del self.pending[obj["nonce"]]
        return scope


def test_protocol_single_use_and_expiry():
    import pytest
    signer=Ed25519PrivateKey.generate()
    wall=[100]
    mono=[10]
    reader=Challenges(signer.public_key(),now=lambda:wall[0],monotonic=lambda:mono[0])
    challenge=reader.issue()
    proof=assertion(signer,challenge,42,"territory",["a"],b"{}",now=100)
    for raw,method,path in ((b"{ }","POST",PATH),(b"{}","GET",PATH),(b"{}","POST",PATH+"x")):
        with pytest.raises(Exception): reader.consume(proof,raw,method,path)
    assert reader.consume(proof,b"{}","POST",PATH)==["a"]
    with pytest.raises(Exception): reader.consume(proof,b"{}","POST",PATH)
    old=assertion(signer,reader.issue(),42,"owner",["a"],b"{}",now=100)
    with pytest.raises(Exception): Challenges(signer.public_key(),now=lambda:100).consume(old,b"{}","POST",PATH)
    wall[0]=105
    mono[0]=15
    with pytest.raises(Exception): reader.consume(old,b"{}","POST",PATH)
    wrong=assertion(Ed25519PrivateKey.generate(),reader.issue(),42,"owner",["a"],b"{}",now=105)
    with pytest.raises(Exception): reader.consume(wrong,b"{}","POST",PATH)
