#!/usr/bin/env python3
"""Synthetic Windows/stdlib client candidate; no automatic retry or real data."""
import argparse,hashlib,ipaddress,json,os,re,socket,ssl,stat,time
from pathlib import Path

LIMIT=4*1024**2
HEX=re.compile(r"[0-9a-f]{64}\Z")
RUN=re.compile(r"[0-9a-f]{32}\Z")
KEYS={"version","synthetic","public","server_ip","port","expires","run_id",
      "size","sha256","ca_sha256","server_sha256","writer_sha256","reader_sha256"}

class Hold(Exception): pass
def sha(x): return hashlib.sha256(x).hexdigest()

def strict_json(data):
    def pairs(xs):
        out={}
        for k,v in xs:
            if k in out: raise Hold()
            out[k]=v
        return out
    return json.loads(data,object_pairs_hook=pairs)

def checked(path,bound):
    # Physical Windows ACL/reparse-point checks are a separately required operator gate.
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or not 0<st.st_size<=bound: raise Hold()
    with path.open("rb") as f:
        data=f.read(bound+1)
    if len(data)!=st.st_size: raise Hold()
    return data

def exclusive(path,data):
    if path.exists() or path.is_symlink(): raise Hold()
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_BINARY",0),0o600),"wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())

def plan(directory,public):
    if not directory.is_absolute() or directory.is_symlink() or not directory.is_dir(): raise Hold()
    m=strict_json(checked(directory/"client.json",4096))
    if type(m) is not dict or set(m)!=KEYS or type(m["version"]) is not int or m["version"]!=1 or m["synthetic"] is not True or m["public"] is not public or not isinstance(m["run_id"],str) or not RUN.fullmatch(m["run_id"]):
        raise Hold()
    if any(type(m[k]) is not int for k in ("size","port","expires")) or not 0<m["size"]<=LIMIT or not 0<m["expires"]-time.time()<=240:
        raise Hold()
    a=ipaddress.IPv4Address(m["server_ip"])
    if str(a)!=m["server_ip"] or (public and (not a.is_global or a.is_multicast or a.is_reserved or m["port"]!=443)) or (not public and (str(a)!="127.0.0.1" or not 1024<=m["port"]<=65535)):
        raise Hold()
    if any(not isinstance(m[k],str) or not HEX.fullmatch(m[k]) for k in ("sha256","ca_sha256","server_sha256","writer_sha256","reader_sha256")):
        raise Hold()
    if len({m[k] for k in ("ca_sha256","server_sha256","writer_sha256","reader_sha256")})!=4:
        raise Hold()
    if sha(checked(directory/"ca.pem",65536))!=m["ca_sha256"]: raise Hold()
    return m

def request(directory,m,role,method,kind,body=b""):
    cert=directory/(role+".pem"); key=directory/(role+".key")
    if sha(ssl.PEM_cert_to_DER_cert(checked(cert,65536).decode("ascii")))!=m[role+"_sha256"]: raise Hold()
    st=key.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or not 0<st.st_size<=65536: raise Hold()
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ctx.maximum_version=ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cafile=str(directory/"ca.pem"))
    ctx.load_cert_chain(str(cert),str(key))
    deadline=time.monotonic()+(m["expires"]-time.time())
    def timeout(conn):
        remain=min(deadline-time.monotonic(),m["expires"]-time.time())
        if remain<=0: raise Hold()
        conn.settimeout(min(5,remain))
    with socket.create_connection((m["server_ip"],m["port"]),timeout=5) as raw:
        timeout(raw)
        with ctx.wrap_socket(raw,server_hostname=m["server_ip"]) as conn:
            if sha(conn.getpeercert(binary_form=True))!=m["server_sha256"]: raise Hold()
            path="/transfer/"+m["run_id"]+"/"+kind+"/synthetic-archive"
            header=(f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n").encode("ascii")
            if method=="PUT":
                header+=f"Content-Length: {len(body)}\r\nContent-Type: application/octet-stream\r\n".encode("ascii")
            timeout(conn); conn.sendall(header+b"\r\n"+body)
            h=bytearray()
            while not h.endswith(b"\r\n\r\n"):
                if len(h)>=8192: raise Hold()
                timeout(conn); b=conn.recv(1)
                if not b: raise Hold()
                h+=b
            line,*headers=h[:-4].decode("ascii").split("\r\n")
            parts=line.split(" ",2)
            if len(parts)!=3 or parts[0]!="HTTP/1.1" or parts[1] not in ("200","201"): raise Hold()
            fields={}
            for line in headers:
                k,v=line.split(": ",1); k=k.lower()
                if k in fields or k not in {"content-length","content-type","connection","cache-control"}: raise Hold()
                fields[k]=v
            if set(fields)!={"content-length","content-type","connection","cache-control"} or fields["connection"]!="close" or fields["cache-control"]!="no-store":
                raise Hold()
            size=int(fields["content-length"])
            expected_type="application/octet-stream" if method=="GET" and kind=="archive" else "application/json"
            if fields["content-type"]!=expected_type or not 0<size<=(m["size"] if expected_type=="application/octet-stream" else 1024):
                raise Hold()
            data=bytearray()
            while len(data)<size:
                timeout(conn); part=conn.recv(min(size-len(data),65536))
                if not part: raise Hold()
                data+=part
            timeout(conn)
            if conn.recv(1): raise Hold()
    expected_status="201" if method=="PUT" else "200"
    if parts[1]!=expected_status: raise Hold()
    return bytes(data)

def execute(directory,m,upload):
    expected={"run_id":m["run_id"],"artifact":"synthetic-archive","size":m["size"],"sha256":m["sha256"]}
    if upload:
        data=checked(directory/"archive.enc",LIMIT)
        if len(data)!=m["size"] or sha(data)!=m["sha256"]: raise Hold()
        # A failed connection may still have committed on the server. No local rerun.
        exclusive(directory/"upload.attempted",b"one synthetic attempt; reconcile independently\n")
        receipt=request(directory,m,"writer","PUT","archive",data)
        if strict_json(receipt)!=expected: raise Hold()
        exclusive(directory/"upload.receipt.json",receipt)
    else:
        if (directory/"download.enc").exists(): raise Hold()
        receipt=request(directory,m,"reader","GET","receipt")
        if strict_json(receipt)!=expected: raise Hold()
        body=request(directory,m,"reader","GET","archive")
        if len(body)!=m["size"] or sha(body)!=m["sha256"]: raise Hold()
        exclusive(directory/"download.enc",body)
        exclusive(directory/"download.receipt.json",receipt)
    print("SYNTHETIC_DIGEST_VERIFIED")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--test-only",action="store_true")
    p.add_argument("--local-fixture",action="store_true")
    p.add_argument("--approved-public-synthetic",action="store_true")
    p.add_argument("--private-files-reviewed",action="store_true")
    p.add_argument("--directory",type=Path)
    p.add_argument("--upload",action="store_true")
    p.add_argument("--download",action="store_true")
    a=p.parse_args()
    if not a.test_only or not a.private_files_reviewed or a.local_fixture==a.approved_public_synthetic or a.upload==a.download or a.directory is None:
        print("OFF"); return 2
    try: execute(a.directory,plan(a.directory,a.approved_public_synthetic),a.upload); return 0
    except (OSError,ValueError,TypeError,KeyError,Hold,ssl.SSLError):
        print("HOLD; no automatic retry"); return 2

if __name__=="__main__": raise SystemExit(main())
