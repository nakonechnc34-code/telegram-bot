"""Owner-authorized signed recovery mailbox over the existing pinned mTLS link.

Default OFF; the root policy binds both routing territories and the sender's
existing certificate. The transport account can stage only signed receipts;
the reader has read-only access and independently validates the signature.
No Telegram or source requests are performed here.
"""
import base64
from datetime import timedelta,timezone
from hashlib import sha256
import hmac
import os
from pathlib import Path
from uuid import UUID

from utils import vendor_periodic_stage as stage,vendor_reverse_snapshot as wire
from utils import vendor_cutover_recovery_wire as recovery

FLAG="WOKKER_VENDOR_PERIODIC_RECOVERY_MAILBOX"
VERSION="wokker-vendor-recovery-mailbox-v1"
POLICY="recovery-mailbox-grant.json"
SPOOL=Path("/var/lib/wokker-vendor-recovery-mailbox")
FILE="signed-recovery.json"
PATH="/vendor-periodic/recovery-mailbox"
DOMAIN=b"wokker-vendor-recovery-mailbox-v1\x00"
MAX_AGE=timedelta(minutes=2)
MIN_REMAINING=timedelta(minutes=6)

def enabled():return os.getenv(FLAG)=="1"

def _uuid(x):return type(x) is str and str(UUID(x))==x

def policy(raw,mapping,base,grant,stamp):
    try:
        g=wire.decode(raw,limit=16384)
        if (type(g) is not dict or set(g)!={"version","epoch","pins","until","base_grant_sha256",
                "alert_grant_sha256","client_fingerprint","route_sha256","routes","max_items",
                "provider_allows_signed_recovery_transfer"}
                or g["version"]!=VERSION or g["provider_allows_signed_recovery_transfer"] is not True
                or g["epoch"]!=grant[0] or g["pins"]!=list(base[0])
                or g["base_grant_sha256"]!=base[3].hex() or g["alert_grant_sha256"]!=grant[3].hex()
                or stage.timestamp(g["until"])!=grant[2] or not grant[1]<=stamp<grant[2]<=base[1]
                or any(type(g[k]) is not str or not wire.HASH.fullmatch(g[k]) for k in ("client_fingerprint","route_sha256"))
                or type(g["routes"]) is not dict or set(g["routes"])!=set(mapping)
                or any(not _uuid(x) for x in g["routes"].values()) or len(set(g["routes"].values()))!=2
                or type(g["max_items"]) is not int or not 1<=g["max_items"]<=199
                or wire.encode(g)!=raw):raise ValueError
        return g,sha256(raw).digest()
    except Exception:raise stage.Stop("permission_required") from None

def root_policy(group,mapping,base,grant,stamp):
    fd=stage.open_directory(stage.CONFIG,0,group,0o750)
    try:return policy(stage.read_file(fd,POLICY,16384,0,group),mapping,base,grant,stamp)
    except OSError:raise stage.Stop("permission_required") from None
    finally:os.close(fd)

def _b64(raw):return base64.b64encode(raw).decode("ascii")

def _unb64(text,limit):
    if type(text) is not str or not 1<=len(text)<=limit*2:raise ValueError
    raw=base64.b64decode(text,validate=True)
    if not 1<=len(raw)<=limit or _b64(raw)!=text:raise ValueError
    return raw

def _rsa():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import padding,rsa
    return x509,hashes,serialization,padding,rsa

def sign(manifest,cert_pem,key_pem):
    """Call only after the actual owner's exact authorize transaction commits."""
    try:
        x509,hashes,serialization,padding,rsa=_rsa()
        cert=x509.load_pem_x509_certificate(cert_pem.encode("ascii"))
        key=serialization.load_pem_private_key(key_pem.encode("ascii"),password=None)
        if (not isinstance(key,rsa.RSAPrivateKey) or key.key_size<2048
                or not isinstance(cert.public_key(),rsa.RSAPublicKey)
                or key.public_key().public_numbers()!=cert.public_key().public_numbers()):raise ValueError
        raw=recovery.canonical(manifest)
        sig=key.sign(DOMAIN+raw,padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
        body=wire.encode({"version":VERSION,"manifest":manifest,
                          "certificate":_b64(cert.public_bytes(serialization.Encoding.DER)),"signature":_b64(sig)})
        if len(body)>wire.MAX_BODY:raise ValueError
        return body
    except Exception:raise stage.Stop("permission_required") from None

def verify(raw,pol,base,grant,stamp,*,accept=False):
    """Validate the entire immutable receipt, including expiry for stored data."""
    try:
        g,_=pol
        e=wire.decode(raw)
        if (type(e) is not dict or set(e)!={"version","manifest","certificate","signature"}
                or e["version"]!=VERSION or wire.encode(e)!=raw):raise ValueError
        cert_der=_unb64(e["certificate"],16384); sig=_unb64(e["signature"],2048)
        if not hmac.compare_digest(sha256(cert_der).hexdigest(),g["client_fingerprint"]):raise ValueError
        x509,hashes,serialization,padding,rsa=_rsa()
        cert=x509.load_der_x509_certificate(cert_der);key=cert.public_key()
        if not isinstance(key,rsa.RSAPublicKey) or key.key_size<2048:raise ValueError
        manifest=e["manifest"];mraw=recovery.canonical(manifest)
        key.verify(sig,DOMAIN+mraw,padding.PSS(mgf=padding.MGF1(hashes.SHA256()),salt_length=32),hashes.SHA256())
        start=stage.timestamp(manifest["not_before"]);end=stage.timestamp(manifest["until"])
        if not cert.not_valid_before_utc<=start<=stamp or end>cert.not_valid_after_utc:raise ValueError
        # The manual validator requires current time inside the receipt.
        # Expired storage is structurally checked at its last valid instant;
        # it is never returned as an active receipt or accepted again.
        cfg=recovery.manifest(mraw,base,grant,min(stamp,end-timedelta(microseconds=1)))
        if (manifest["route_sha256"]!=g["route_sha256"] or len(manifest["items"])>g["max_items"]
                or any(g["routes"].get(x["restaurant_key"])!=x["binding_revision"] for x in manifest["items"])):
            raise ValueError
        if accept and (stamp-start>MAX_AGE or end-stamp<MIN_REMAINING):raise ValueError
        return cfg,stamp<end
    except Exception:raise stage.Stop("permission_required") from None

def receipt_ack(cfg):
    manifest,digest=cfg
    return wire.encode({"state":"installed","receipt":manifest["receipt"],"manifest_sha256":digest})

class Mailbox:
    def __init__(self,fd,uid,group,read_policy):
        self.fd=fd;self.uid=uid;self.group=group;self.read_policy=read_policy;self.initial=None

    def _policy(self,mapping,base,grant,stamp):
        p=self.read_policy(mapping,base,grant,stamp)
        if self.initial is None:self.initial=p[1]
        elif p[1]!=self.initial:raise stage.Stop("permission_changed")
        return p

    def _stored(self,pol,base,grant,stamp):
        try:raw=stage.read_file(self.fd,FILE,wire.MAX_BODY,self.uid,self.group)
        except FileNotFoundError:return None
        return verify(raw,pol,base,grant,stamp)

    def current(self,mapping,base,grant,stamp):
        p=self._policy(mapping,base,grant,stamp)
        stored=self._stored(p,base,grant,stamp)
        return stored[0] if stored and stored[1] else None

    def install(self,raw,mapping,base,grant,stamp,peer_fingerprint):
        p=self._policy(mapping,base,grant,stamp)
        if not hmac.compare_digest(p[0]["client_fingerprint"],peer_fingerprint):raise stage.Stop("permission_required")
        candidate,active=verify(raw,p,base,grant,stamp,accept=True)
        if not active:raise stage.Stop("permission_expired")
        old=self._stored(p,base,grant,stamp)
        if old:
            if old[1]:
                if old[0]!=candidate:raise stage.Stop("permission_changed")
                return receipt_ack(candidate) # exact idempotent transfer only
            if (candidate[0]["receipt"]==old[0][0]["receipt"]
                    or stage.timestamp(candidate[0]["not_before"])<=stage.timestamp(old[0][0]["not_before"])):
                raise stage.Stop("permission_changed")
        stage.publish(self.fd,FILE,raw)
        return receipt_ack(candidate)

    def purge_expired(self,mapping,base,grant,stamp):
        p=self._policy(mapping,base,grant,stamp)
        stored=self._stored(p,base,grant,stamp)
        if stored and not stored[1]:
            # Only the transport (sole writer) calls this. Expired envelope
            # never authorizes proof; no raw manifest remains after cleanup.
            os.unlink(FILE,dir_fd=self.fd);os.fsync(self.fd)
