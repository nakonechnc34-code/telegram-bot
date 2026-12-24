"""Local synthetic-only certificate pair generation and host probe client.
Run with: python -m scripts.vendor_inner_tls_host_fixture generate <new-private-dir>
Never prints or transmits certificate private keys, except to its own TLS context.
"""
import argparse
import asyncio
import base64
import hashlib
import hmac
import json
import os
import ssl
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from aiohttp import ClientSession, ClientTimeout, TraceConfig
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from utils import vendor_inner_tls_probe as p

URL="wss://"+p.HOST+p.PATH


def pair(label,now,issuer=None,server=False):
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,label)])
    builder=(x509.CertificateBuilder().subject_name(name)
        .issuer_name(name if issuer is None else issuer[0].subject)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1))
        .not_valid_after(now+timedelta(minutes=30))
        .add_extension(x509.BasicConstraints(ca=issuer is None,
                    path_length=0 if issuer is None else None),critical=True))
    if issuer is not None:
        builder=builder.add_extension(x509.ExtendedKeyUsage([
            ExtendedKeyUsageOID.SERVER_AUTH if server else ExtendedKeyUsageOID.CLIENT_AUTH]),critical=False)
        if server:
            builder=builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(p.HOST)]),critical=False)
    return builder.sign(key if issuer is None else issuer[1],hashes.SHA256()),key


def cert_pem(pair):
    return pair[0].public_bytes(serialization.Encoding.PEM).decode("ascii")


def key_pem(pair):
    return pair[1].private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode("ascii")


def encoded(pem):
    return base64.b64encode(pem.encode("ascii")).decode("ascii")


def pin(pair):
    return hashlib.sha256(pair[0].public_bytes(serialization.Encoding.DER)).hexdigest()


def generate_values(now=None):
    now=now or datetime.now(timezone.utc)
    now=now.replace(microsecond=0)
    server_ca=pair("WOKKER synthetic server CA",now)
    client_ca=pair("WOKKER synthetic client CA",now)
    server=pair("WOKKER synthetic server",now,server_ca,server=True)
    client=pair("WOKKER synthetic client",now,client_ca)
    fmt=lambda date:date.strftime("%Y-%m-%dT%H:%M:%SZ")
    server_values={"ENABLED":"1","RUN_ID":str(uuid4()),"NOT_BEFORE":fmt(now),
        "UNTIL":fmt(now+timedelta(minutes=10)),"SERVER_CERT_PEM_B64":encoded(cert_pem(server)),
        "SERVER_KEY_PEM_B64":encoded(key_pem(server)),"CLIENT_CA_PEM_B64":encoded(cert_pem(client_ca)),"CLIENT_PIN":pin(client)}
    client_values={"CLIENT_CERT_PEM_B64":encoded(cert_pem(client)),"CLIENT_KEY_PEM_B64":encoded(key_pem(client)),
        "SERVER_CA_PEM_B64":encoded(cert_pem(server_ca)),"SERVER_PIN":pin(server)}
    return ({p.PREFIX+k:v for k,v in server_values.items()},
            {p.PREFIX+k:v for k,v in client_values.items()})


def write_private(path,values):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="ascii") as f:
        json.dump(values,f,separators=(",",":"))


def generate(directory):
    directory=Path(directory)
    directory.mkdir(mode=0o700,parents=False,exist_ok=False)
    server,client=generate_values()
    write_private(directory/"server-settings.private.json",server)
    write_private(directory/"client-settings.private.json",client)


def read_private(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>100000:
        raise p.Reject("settings")
    if os.name=="posix" and stat.S_IMODE(path.stat().st_mode)&0o077:
        raise p.Reject("settings")
    # Read only the exact synthetic settings file, not the environment.
    values=json.loads(path.read_text(encoding="ascii"))
    expected={p.PREFIX+k for k in ("CLIENT_CERT_PEM_B64","CLIENT_KEY_PEM_B64","SERVER_CA_PEM_B64","SERVER_PIN")}
    if type(values) is not dict or set(values)!=expected:
        raise p.Reject("settings")
    return values


async def run_probe(values):
    ctx,expected_pin=p.context_client(values)
    trace=TraceConfig()
    async def reject_redirect(*_):
        raise p.Reject("redirect")
    trace.on_request_redirect.append(reject_redirect)
    # Explicit fixed external hostname, verified outer public TLS, no ambient
    # proxy or credentials. All inner authentication uses its private CA.
    async with ClientSession(timeout=ClientTimeout(total=10),trust_env=False,
                             trace_configs=[trace]) as session:
        async with session.ws_connect(URL,ssl=ssl.create_default_context(),
                protocols=(p.SUBPROTOCOL,),max_msg_size=p.FRAME,compress=0) as ws:
            if ws.protocol!=p.SUBPROTOCOL:
                raise p.Reject("protocol")
            channel=p.InnerTLS(ws,ctx,server=False,hostname=p.HOST)
            await channel.handshake(expected_pin)
            challenge=await channel.read_message()
            if not p.CHALLENGE_RE.fullmatch(challenge):
                raise p.Reject("challenge")
            await channel.send_message(b"WOKKER_PROBE_V1:"+challenge)
            if not hmac.compare_digest(await channel.read_message(),b"WOKKER_PROBE_OK:"+challenge):
                raise p.Reject("heartbeat")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=("generate","check"))
    parser.add_argument("path")
    args=parser.parse_args()
    try:
        if args.action=="generate":
            generate(args.path)
            print("Created private synthetic server/client settings. Do not share or commit.")
        else:
            asyncio.run(asyncio.wait_for(run_probe(read_private(args.path)),12))
            print("Synthetic mutual TLS heartbeat verified.")
        return 0
    except Exception:
        print("Synthetic probe unavailable or refused; no details emitted.")
        return 1


if __name__=="__main__":
    raise SystemExit(main())
